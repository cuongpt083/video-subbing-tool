import os
import sys
import subprocess
import glob
import re
import urllib.request
import wave
import unicodedata
import webvtt
from deep_translator import GoogleTranslator
from piper import PiperVoice, PiperConfig

# Cấu hình
DEFAULT_URL = "https://www.youtube.com/watch?v=k4FrxyDibyc"
WORK_DIR = "dubbing_workspace_gpu"
MODEL_NAME = "vi_VN-25hours_single-low"
MODEL_ONNX = f"{MODEL_NAME}.onnx"
MODEL_CONFIG = f"{MODEL_NAME}.onnx.json"

MODEL_URL = f"https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/vi/vi_VN/25hours_single/low/{MODEL_ONNX}"
CONFIG_URL = f"https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/vi/vi_VN/25hours_single/low/{MODEL_CONFIG}"

# Batch size khi merge audio bang FFmpeg (tranh WinError 206 command line qua dai)
FFMPEG_INPUT_BATCH = 80


def download_file(url, target_path):
    """Tải file từ internet sử dụng urllib có User-Agent header."""
    if not os.path.exists(target_path):
        print(f"Đang tải {os.path.basename(target_path)}...")
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req) as response, open(target_path, 'wb') as out_file:
            out_file.write(response.read())
        print(f"-> Đã tải xong: {target_path}")

def timestamp_to_seconds(ts_str):
    """Chuyển đổi timestamp 'HH:MM:SS.mmm' thành số giây."""
    parts = ts_str.split(':')
    if len(parts) == 3:
        h, m, s = parts
    elif len(parts) == 2:
        h = 0
        m, s = parts
    else:
        return 0.0
    return float(h) * 3600 + float(m) * 60 + float(s)

def clean_sub_text(text):
    """Lọc thẻ HTML và xóa tất cả ký tự đặc biệt/dấu câu gây lỗi Missing Phoneme trong Piper TTS."""
    clean = re.sub(r'<[^>]+>', '', text)
    # Chỉ giữ lại chữ cái Tiếng Việt/Tiếng Anh và khoảng trắng (bỏ số, dấu câu, ký tự đặc biệt)
    clean = re.sub(r"[^a-zA-Z\sàáảãạăắằẳẵặâấầẩậèéẻẽẹêếềểễệđìíỉĩịòóỏõọôốồổỗộơớờởỡợùúủũụưứừửữựỳýỷỹỵÀÁẢÃẠĂẮẰẲẴẶÂẤẦẨẪẬÈÉẺẼẸẾỀỂỄỆĐÌÍỈĨỊÒÓỎÕỌÔỐỒỔỖỘƠỚỜỞỠỢÙÚỦŨỤƯỨỪỬỮỰỲÝỶỸỴ]", " ", clean)
    clean = re.sub(r'\s+', ' ', clean).strip()
    if not re.search(r'[a-zA-Zàáảãạăắằẳẵặâấầẩẫậèéẻẽẹêếềểễệđìíỉĩịòóỏõọôốồổỗộơớởỡợùúủũụưứừửữựỳýỷỹỵ]', clean):
        return ""
    return clean

def download_assets(url, work_dir):
    """Bước 1: Tải Subtitle và Video bằng yt-dlp (Tối ưu chống lỗi 429 bng file local)."""
    os.makedirs(work_dir, exist_ok=True)
    print("\n--- [BƯỚC 1] Kiểm tra và Tải Subtitle/Video từ YouTube ---")

    # 1. Ưu tiên tìm file .vtt sẵn có trong workspace hoặc thư mục cha
    existing_vtts = glob.glob(os.path.join(work_dir, "subtitle*.vtt"))
    if not existing_vtts:
        # Tìm file phụ đề .vtt ở thư mục gốc scratch (ví dụ test_sub.vi.vtt)
        parent_vtts = glob.glob("*.vtt") + glob.glob("../*.vtt")
        if parent_vtts:
            vi_parent = next((f for f in parent_vtts if ".vi." in f), parent_vtts[0])
            dest_vtt = os.path.join(work_dir, "subtitle.vi.vtt")
            import shutil
            shutil.copy(vi_parent, dest_vtt)
            existing_vtts = [dest_vtt]
            print(f"-> Đã tái sử dụng file phụ đề có sẵn: {vi_parent}")

    if existing_vtts:
        vtt_path = next((f for f in existing_vtts if ".vi." in f), existing_vtts[0])
        print(f"-> Dùng file phụ đề sẵn có: {vtt_path}")
    else:
        sub_cmd = [
            "yt-dlp",
            "--write-subs", "--write-auto-subs",
            "--sub-lang", "vi,en",
            "--skip-download",
            "-o", os.path.join(work_dir, "subtitle.%(ext)s"),
            url
        ]
        try:
            subprocess.run(sub_cmd, check=True)
        except subprocess.CalledProcessError:
            fallback_vtts = glob.glob("*.vtt")
            if fallback_vtts:
                vtt_path = next((f for f in fallback_vtts if ".vi." in f), fallback_vtts[0])
                print(f"-> Phát hiện lỗi 429, tự động dùng phụ đề có sẵn: {vtt_path}")
                return vtt_path, os.path.join(work_dir, "video_nosound.mp4")
            raise

        existing_vtts = glob.glob(os.path.join(work_dir, "subtitle*.vtt"))
        vtt_path = next((f for f in existing_vtts if ".vi." in f), existing_vtts[0])

    video_path = os.path.join(work_dir, "video_nosound.mp4")
    if not (os.path.exists(video_path) and os.path.getsize(video_path) > 100000):
        # Kiểm tra xem workspace cũ có video chưa để copy sang
        old_video = os.path.join("dubbing_workspace", "video_nosound.mp4")
        if os.path.exists(old_video) and os.path.getsize(old_video) > 100000:
            import shutil
            shutil.copy(old_video, video_path)
            print(f"-> Đã sao chép video sẵn có sang workspace GPU: {video_path}")
        else:
            video_cmd = [
                "yt-dlp",
                "-f", "bestvideo[ext=mp4]/bestvideo",
                "-o", video_path,
                url
            ]
            subprocess.run(video_cmd, check=True)

    return vtt_path, video_path

def generate_speech_piper_gpu(cues, work_dir, model_path, config_path, is_vietnamese=True):
    """Bước 2: Sinh âm thanh bằng Piper TTS chạy trên GPU local."""
    print("\n--- [BƯỚC 2] Khởi tạo Model Piper TTS trên GPU Local ---")

    import onnxruntime as ort
    providers = ort.get_available_providers()
    print(f"-> Danh sách Execution Providers khả dụng trong hệ thống: {providers}")

    use_cuda = "CUDAExecutionProvider" in providers
    voice = None

    if use_cuda:
        try:
            print("🚀 ang thử khởi tạo Piper TTS trên NVIDIA GPU CUDA...")
            voice = PiperVoice.load(
                model_path,
                config_path=config_path,
                use_cuda=True
            )
            print("🚀 [GPU THÀNH CÔNG] Piper TTS đã sẵn sàng chạy trên GPU CUDA!")
        except Exception as cuda_err:
            print(f"⚠️ [CUDA DLL MISSING] Không thể tải CUDA provider ({cuda_err}). Tự động chuyển sang CPU...")
            use_cuda = False

    if not voice:
        print("💻 [CPU FALLBACK] Đang chạy Piper TTS trên CPU...")
        voice = PiperVoice.load(
            model_path,
            config_path=config_path,
            use_cuda=False
        )

    translator = GoogleTranslator(source='auto', target='vi') if not is_vietnamese else None
    audio_files = []
    total_cues = len(cues)
    print(f"Bắt đầu sinh giọng lồng tiếng cho {total_cues} câu phụ đề...")

    for idx, cue in enumerate(cues):
        text = clean_sub_text(cue.text)
        if text and translator:
            try:
                text = translator.translate(text)
                text = clean_sub_text(text)
            except Exception:
                pass

        temp_wav = os.path.join(work_dir, f"sub_{idx:04d}.wav")
        if text:
            try:
                stderr_fd = os.dup(2)
                devnull = os.open(os.devnull, os.O_WRONLY)
                os.dup2(devnull, 2)
                try:
                    with wave.open(temp_wav, "wb") as wav_file:
                        voice.synthesize_wav(text, wav_file)
                finally:
                    os.dup2(stderr_fd, 2)
                    os.close(stderr_fd)
                    os.close(devnull)
                audio_files.append((cue, temp_wav))
            except Exception as e:
                err_msg = str(e)
                if "Missing phoneme" in err_msg:
                    print(f"  [Cảnh báo] Câu {idx} chứa ký tự không được Piper hỗ trợ, bỏ qua: '{text[:50]}...'")
                else:
                    print(f"  [Cảnh báo] Lỗi sinh câu {idx}: {e}")
                audio_files.append((cue, None))
        else:
            audio_files.append((cue, None))

        if (idx + 1) % 50 == 0 or (idx + 1) == total_cues:
            print(f"  Tiến độ GPU: {idx + 1}/{total_cues} câu ({(idx + 1)/total_cues*100:.1f}%)")

    return audio_files

def get_audio_duration(file_path):
    """Lấy độ dài file audio."""
    cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        file_path
    ]
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True)
    return float(res.stdout.strip())

def _merge_batch(batch, work_dir, batch_idx):
    """Merge một batch các file audio thành một file wav trung gian."""
    filter_parts = []
    inputs = []
    audio_idx = 0
    silence_idx = 0
    current_time = 0.0

    for cue, audio_file in batch:
        if not audio_file or not os.path.exists(audio_file):
            continue

        start_sec = timestamp_to_seconds(cue.start)
        end_sec = timestamp_to_seconds(cue.end)
        allowed_dur = max(end_sec - start_sec, 0.5)
        actual_dur = get_audio_duration(audio_file)

        # Chèn khoảng lặng nếu cần
        if start_sec > current_time:
            silence_dur = start_sec - current_time
            filter_parts.append(
                f"anullsrc=r=22050:cl=stereo,atrim=duration={silence_dur:.3f}[silence{silence_idx}];"
            )
            inputs.append(f"[silence{silence_idx}]")
            silence_idx += 1
            current_time = start_sec

        # Điều chỉnh tốc độ audio nếu cần
        tempo = actual_dur / allowed_dur
        if tempo > 1.05:
            tempo_clamped = min(tempo, 2.0)
            filter_parts.append(
                f"[{audio_idx:d}:a]atempo={tempo_clamped:.3f}[a{audio_idx:d}];"
            )
            inputs.append(f"[a{audio_idx:d}]")
            effective_dur = actual_dur / tempo_clamped
        else:
            inputs.append(f"[{audio_idx:d}:a]")
            effective_dur = actual_dur

        current_time += effective_dur
        audio_idx += 1

    if not inputs:
        return None

    concat_filter = "".join(filter_parts) + "".join(inputs) + f"concat=n={len(inputs)}:v=0:a=1[aout]"
    output_wav = os.path.join(work_dir, f"batch_{batch_idx:04d}.wav")

    ffmpeg_cmd = ["ffmpeg", "-y"]
    for cue, audio_file in batch:
        if audio_file and os.path.exists(audio_file):
            ffmpeg_cmd.extend(["-i", audio_file])

    ffmpeg_cmd.extend([
        "-filter_complex", concat_filter,
        "-map", "[aout]",
        "-c:a", "pcm_s16le",
        output_wav
    ])

    subprocess.run(ffmpeg_cmd, check=True)
    return output_wav

def process_and_merge_audio(audio_files, work_dir):
    """Đồng bộ timing và nối audio bằng FFmpeg theo batch để tránh WinError 206."""
    print("\n--- [BƯỚC 2] Xử lý đồng bộ timing và ghép các câu thoại TTS ---")

    # Chỉ lấy các file audio hợp lệ
    valid_audio_files = [(cue, audio) for cue, audio in audio_files if audio and os.path.exists(audio)]
    if not valid_audio_files:
        raise RuntimeError("Không có audio nào để ghép!")

    # Chia thành các batch nhỏ để tránh command line quá dài
    batches = []
    for i in range(0, len(valid_audio_files), FFMPEG_INPUT_BATCH):
        batches.append(valid_audio_files[i:i + FFMPEG_INPUT_BATCH])

    print(f"-> Chia {len(valid_audio_files)} file audio thành {len(batches)} batch (mỗi batch tối đa {FFMPEG_INPUT_BATCH} file)")

    # Merge từng batch
    batch_outputs = []
    for batch_idx, batch in enumerate(batches):
        print(f"  -> Đang xử lý batch {batch_idx + 1}/{len(batches)}...")
        batch_output = _merge_batch(batch, work_dir, batch_idx)
        if batch_output:
            batch_outputs.append(batch_output)

    # Nối các batch lại với nhau bằng concat demuxer
    if len(batch_outputs) == 1:
        final_wav = batch_outputs[0]
    else:
        # Dùng forward slashes de tranh loi escape tren Windows
        concat_list = os.path.join(work_dir, "batch_concat_list.txt")
        with open(concat_list, "w", encoding="utf-8") as f:
            for wav in batch_outputs:
                wav_posix = wav.replace("\\", "/")
                f.write(f"file '{wav_posix}'\n")

        final_wav = os.path.join(work_dir, "dubbed_voice_gpu_all.wav")
        # Re-encode thay vi copy de tranh loi codec mismatch giua cac batch
        subprocess.run([
            "ffmpeg", "-y",
            "-f", "concat",
            "-safe", "0",
            "-i", concat_list,
            "-c:a", "pcm_s16le",
            final_wav
        ], check=True)

    # Chuyển sang mp3
    output_audio = os.path.join(work_dir, "dubbed_voice_gpu.mp3")
    subprocess.run([
        "ffmpeg", "-y",
        "-i", final_wav,
        "-c:a", "libmp3lame",
        "-b:a", "192k",
        output_audio
    ], check=True)

    return output_audio

def merge_video_and_audio(video_path, audio_path, output_path):
    """Bước 3: Ghép Audio lồng tiếng vào Video."""
    print("\n--- [BƯỚC 3] Ghép Audio GPU lồng tiếng vào Video ---")
    cmd = [
        "ffmpeg", "-y",
        "-i", video_path,
        "-i", audio_path,
        "-c:v", "copy",
        "-c:a", "aac",
        "-shortest",
        output_path
    ]
    subprocess.run(cmd, check=True)
    print(f"\n🎉 HOÀN THÀNH! Video lồng tiếng GPU đã được xuất tại: {os.path.abspath(output_path)}")

def main():
    url = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_URL
    output_final = "video_dubbed_gpu_output.mp4"

    print("==========================================================")
    print(" HỆ THỐNG TỰ ĐỘNG LỒNG TIẾNG VIDEO (LOCAL GPU PIPER TTS) ")
    print("==========================================================")

    # 1. Tải Model Piper Tiếng Việt nếu chưa có
    download_file(MODEL_URL, MODEL_ONNX)
    download_file(CONFIG_URL, MODEL_CONFIG)

    # 2. Tải Assets & Phụ đề
    vtt_path, video_path = download_assets(url, WORK_DIR)
    cues = list(webvtt.read(vtt_path))

    # 3. Chạy TTS trên Local GPU
    is_vietnamese = ".vi." in vtt_path
    audio_files = generate_speech_piper_gpu(cues, WORK_DIR, MODEL_ONNX, MODEL_CONFIG, is_vietnamese=is_vietnamese)

    # 4. Ghép Audio & Video
    dubbed_audio = process_and_merge_audio(audio_files, WORK_DIR)
    merge_video_and_audio(video_path, dubbed_audio, output_final)

if __name__ == "__main__":
    main()
