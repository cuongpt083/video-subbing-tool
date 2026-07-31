import os
import sys
import subprocess
import glob
import asyncio
import re
import webvtt
import edge_tts
from deep_translator import GoogleTranslator

# Các cấu hình mặc định
DEFAULT_URL = "https://www.youtube.com/watch?v=k4FrxyDibyc"
VOICE = "vi-VN-NamMinhNeural"  # Giọng nam tiếng Việt của Microsoft Edge (hoặc 'vi-VN-HoaiMyNeural' cho giọng nữ)
WORK_DIR = "dubbing_workspace"

def timestamp_to_seconds(ts_str):
    """Chuyển đổi timestamp 'HH:MM:SS.mmm' thành số giây (float)."""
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
    """Xóa các thẻ định dạng HTML trong văn bản phụ đề."""
    clean = re.sub(r'<[^>]+>', '', text)
    clean = re.sub(r'\s+', ' ', clean).strip()
    return clean

def download_assets(url, work_dir):
    """Bước 1: Tải Subtitle và Video (no-sound) bằng yt-dlp (có cache nếu đã tải trước đó)."""
    os.makedirs(work_dir, exist_ok=True)
    print("\n--- [BƯỚC 1] Kiểm tra và Tải Subtitle / Video (No-Sound) từ YouTube ---")

    # Kiểm tra xem file phụ đề đã tồn tại chưa
    existing_vtts = glob.glob(os.path.join(work_dir, "subtitle*.vtt"))
    if existing_vtts:
        vtt_path = next((f for f in existing_vtts if ".vi." in f), existing_vtts[0])
        print(f"-> Phát hiện phụ đề đã được tải trưc đó: {vtt_path} (Bỏ qua tải mới để tránh lỗi 429)")
    else:
        print("Đang tải phụ đề...")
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
        except subprocess.CalledProcessError as e:
            # Dự phòng: thử tìm xem có bất k file .vtt nào trong thư mục hiện tại để dùng thay thế không
            fallback_vtts = glob.glob("*.vtt")
            if fallback_vtts:
                vtt_path = next((f for f in fallback_vtts if ".vi." in f), fallback_vtts[0])
                print(f"-> Sử dụng file phụ đề dự phòng: {vtt_path}")
                return vtt_path, os.path.join(work_dir, "video_nosound.mp4")
            else:
                raise e

        existing_vtts = glob.glob(os.path.join(work_dir, "subtitle*.vtt"))
        if not existing_vtts:
            raise FileNotFoundError("Không tìm thấy file phụ đề nào được tải về (.vtt)")
        vtt_path = next((f for f in existing_vtts if ".vi." in f), existing_vtts[0])
        print(f"-> Đã chọn file phụ đề: {vtt_path}")

    # Kiểm tra xem video không tiếng đã tải chưa
    video_path = os.path.join(work_dir, "video_nosound.mp4")
    if os.path.exists(video_path) and os.path.getsize(video_path) > 100000:
        print(f"-> Phát hiện video đã tải sẵn: {video_path} (Bỏ qua tải lại)")
    else:
        print("Đang tải video (không lấy tiếng)...")
        video_cmd = [
            "yt-dlp",
            "-f", "bestvideo[ext=mp4]/bestvideo",
            "-o", video_path,
            url
        ]
        subprocess.run(video_cmd, check=True)
        print(f"-> Đã tải xong video: {video_path}")

    return vtt_path, video_path

async def generate_speech_for_cues(cues, work_dir, voice, is_vietnamese=True):
    """Tạo file audio bằng edge-tts cho từng câu phụ đề (dịch tự động sang Tiếng Việt nếu cần).
    Hỗ trợ resume: nếu file sub_*.mp3 đã tồn tại thì bỏ qua, chỉ tạo lại các file còn thiếu.
    Retry khi gặp lỗi network.
    """
    audio_files = []
    print(f"Đang sinh giọng nói TTS (Giọng: {voice})...")
    translator = GoogleTranslator(source='auto', target='vi') if not is_vietnamese else None

    if not is_vietnamese:
        print("-> Phụ đề gốc là Tiếng Anh. Đang bật chế độ TỰ ĐỘNG DỊCH SANG TIẾNG VIỆT...")

    for idx, cue in enumerate(cues):
        text = clean_sub_text(cue.text)

        # Nếu phụ đề gốc là Tiếng Anh, tiến hành dịch tự động sang Tiếng Việt
        if text and translator:
            try:
                translated_text = translator.translate(text)
                if translated_text:
                    text = translated_text
            except Exception as tr_err:
                print(f"  [Cảnh báo] Không thể dịch câu {idx}, giữ nguyên văn bản.")

        temp_mp3 = os.path.join(work_dir, f"sub_{idx:04d}.mp3")

        # RESUME: nếu file đã có và hợp lệ thì bỏ qua
        if os.path.exists(temp_mp3) and os.path.getsize(temp_mp3) > 1000:
            if idx % 50 == 0:
                print(f"  [{idx}] Đã có file audio, bỏ qua.")
            audio_files.append((cue, temp_mp3))
            continue

        if not text:
            audio_files.append((cue, None))
            continue

        # Tạo TTS với retry (tối đa 3 lần)
        for attempt in range(1, 4):
            try:
                communicate = edge_tts.Communicate(text, voice)
                await communicate.save(temp_mp3)
                audio_files.append((cue, temp_mp3))
                break
            except Exception as e:
                print(f"  [Cảnh báo] Lỗi TTS câu {idx} (lần thử {attempt}/3): {e}")
                if attempt == 3:
                    print(f"  [Cảnh báo] Bỏ qua câu {idx} sau 3 lần thử.")
                    audio_files.append((cue, None))
                else:
                    await asyncio.sleep(2 ** attempt)

    return audio_files

def get_audio_duration(file_path):
    """Lấy độ dài file audio (tính bằng giây) sử dụng ffprobe."""
    cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        file_path
    ]
    result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True)
    return float(result.stdout.strip())

def process_and_merge_audio(audio_files, work_dir):
    """Bước 2: Xử lý timing, ghép audio và khoảng lặng bằng ffmpeg filter concat."""
    print("\n--- [BƯỚC 2] Xử lý đồng bộ timing và ghép các câu thoại TTS ---")

    filter_complex = []
    inputs = []
    input_idx = 0
    current_time = 0.0

    for idx, (cue, audio_file) in enumerate(audio_files):
        if not audio_file or not os.path.exists(audio_file):
            continue

        start_sec = timestamp_to_seconds(cue.start)
        end_sec = timestamp_to_seconds(cue.end)
        allowed_dur = max(end_sec - start_sec, 0.5)

        actual_dur = get_audio_duration(audio_file)

        # 1. Chèn khoảng lặng trước câu thoại (nếu start_sec lớn hơn current_time)
        if start_sec > current_time:
            silence_dur = start_sec - current_time
            filter_complex.append(f"anullsrc=r=44100:cl=stereo,atrim=duration={silence_dur:.3f}[s{input_idx}];")
            inputs.append(f"[s{input_idx}]")
            input_idx += 1
            current_time = start_sec

        # 2. Điều chỉnh tốc độ audio nếu cần (nếu câu TTS dài hơn thời gian phụ đề cho phép)
        tempo = actual_dur / allowed_dur
        if tempo > 1.05:
            # Tăng tốc độ tối đa 2.0x để không bị vỡ giọng
            tempo_clamped = min(tempo, 2.0)
            filter_complex.append(f"[{input_idx:d}:a]atempo={tempo_clamped:.3f}[a{input_idx:d}];")
            inputs.append(f"[a{input_idx:d}]")
            effective_dur = actual_dur / tempo_clamped
        else:
            inputs.append(f"[{input_idx:d}:a]")
            effective_dur = actual_dur

        # Cập nhật mốc thời gian hiện tại
        current_time += effective_dur

    # Nối tất cả các đoạn audio
    concat_filter = "".join(filter_complex) + "".join(inputs) + f"concat=n={len(inputs)}:v=0:a=1[aout]"

    output_audio = os.path.join(work_dir, "dubbed_voice.mp3")

    # Construction ffmpeg command
    ffmpeg_cmd = ["ffmpeg", "-y"]

    # Input các file mp3 từng câu
    for idx, (cue, audio_file) in enumerate(audio_files):
        if audio_file and os.path.exists(audio_file):
            ffmpeg_cmd.extend(["-i", audio_file])

    ffmpeg_cmd.extend([
        "-filter_complex", concat_filter,
        "-map", "[aout]",
        "-c:a", "libmp3lame",
        "-b:a", "192k",
        output_audio
    ])

    print("Đang thực hiện ghép audio hoàn chỉnh bằng FFmpeg...")
    subprocess.run(ffmpeg_cmd, check=True)
    print(f"-> Đã tạo xong audio lồng tiếng: {output_audio}")
    return output_audio

def merge_video_and_audio(video_path, audio_path, output_path):
    """Bước 3: Ghép audio vào video không tiếng bằng FFmpeg."""
    print("\n--- [BƯỚC 3] Ghép Audio lồng tiếng vào Video bằng FFmpeg ---")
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
    print(f"\n🎉 HOÀN THÀNH! Video lng tiếng đã được xuất tại: {os.path.abspath(output_path)}")

async def main():
    url = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_URL
    output_final = "video_dubbed_output.mp4"

    print("==================================================")
    print(" HỆ THỐNG TỰ ĐỘNG LỒNG TIẾNG VIDEO YOUTUBE (TTS) ")
    print("==================================================")

    try:
        # Bước 1: Tải Sub & Video
        vtt_path, video_path = download_assets(url, WORK_DIR)

        # Đọc file phụ đề VTT
        cues = list(webvtt.read(vtt_path))
        print(f"-> Tổng số câu phụ đề cần đọc: {len(cues)}")

        # Bước 2: Tạo giọng nói TTS & Đồng bộ Timing
        is_vietnamese = ".vi." in vtt_path
        audio_files = await generate_speech_for_cues(cues, WORK_DIR, VOICE, is_vietnamese=is_vietnamese)
        dubbed_audio_path = process_and_merge_audio(audio_files, WORK_DIR)

        # Bước 3: Ghép Audio & Video
        merge_video_and_audio(video_path, dubbed_audio_path, output_final)

    except Exception as e:
        print(f"\n❌ Đã xảy ra lỗi: {e}")

if __name__ == "__main__":
    asyncio.run(main())
