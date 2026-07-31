"""
auto_dubbing_xtts.py
Lồng tiếng video tự động bằng XTTS v2 (Coqui TTS) với voice cloning.
Chạy trong môi trường Python 3.11: tts_env\Scripts\python.exe auto_dubbing_xtts.py [URL]
"""
import os
import sys
import subprocess
import glob
import re
import urllib.request
import shutil
import webvtt
from deep_translator import GoogleTranslator

# ==============================================================
# CẤU HÌNH
# ==============================================================
DEFAULT_URL    = "https://www.youtube.com/watch?v=k4FrxyDibyc"
WORK_DIR       = "dubbing_workspace_xtts"
OUTPUT_FINAL   = "video_dubbed_xtts_output.mp4"
LANGUAGE       = "vi"              # Ngôn ngữ đầu ra (tiếng Việt)

# Thời điểm trích xuất audio gốc để clone giọng (giây)
SPEAKER_CLIP_START = 30            # Bắt đầu lấy mẫu giọng từ giây thứ 30
SPEAKER_CLIP_DUR   = 10            # Độ dài mẫu giọng (giây), nên 6-12s

# ==============================================================


def download_file(url, target_path):
    """Tải file từ internet với User-Agent header."""
    if not os.path.exists(target_path):
        print(f"Dang tai {os.path.basename(target_path)}...")
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req) as resp, open(target_path, "wb") as f:
            f.write(resp.read())
        print(f"-> Da tai xong: {target_path}")


def timestamp_to_seconds(ts_str):
    """Chuyển 'HH:MM:SS.mmm' hoặc 'MM:SS.mmm' sang float giây."""
    parts = ts_str.split(":")
    if len(parts) == 3:
        h, m, s = parts
    elif len(parts) == 2:
        h, m, s = 0, *parts
    else:
        return 0.0
    return float(h) * 3600 + float(m) * 60 + float(s)


def clean_text(text):
    """Làm sạch thẻ HTML và ký tự không phải chữ/số tiếng Việt."""
    clean = re.sub(r"<[^>]+>", "", text)
    allowed_chars = (
        r"a-zA-Z0-9\s"
        r"àáảãạăắằẳẵặâấầẩẫậèéẻẽẹêếềểễệđìíỉĩịòóỏõọôốồổỗộơớờởỡợùúủũụưứừửữựỳýỷỹỵ"
        r"ÀÁẢÃẠĂẮẰẲẴẶÂẤẦẨẪẬÈÉẺẼẸÊẾỀỂỄỆĐÌÍỈĨỊÒÓỎÕỌÔỐỒỔỖỘƠỚỜỞỠỢÙÚỦŨỤƯỨỪỬỮỰỲÝỶỸỴ"
        r",\.\!\?"
    )
    clean = re.sub(rf"[^{allowed_chars}]", " ", clean)
    clean = re.sub(r"\s+", " ", clean).strip()
    if not re.search(r"[\w\d]", clean):
        return ""
    return clean


def download_assets(url, work_dir):
    """Bước 1: Tải video + phụ đề bằng yt-dlp."""
    os.makedirs(work_dir, exist_ok=True)
    print("\n--- [BUOC 1] Kiem tra & Tai Subtitle/Video ---")

    # --- Phụ đề ---
    existing_vtts = glob.glob(os.path.join(work_dir, "subtitle*.vtt"))
    if not existing_vtts:
        parent_vtts = glob.glob("*.vtt") + glob.glob("../*.vtt")
        if parent_vtts:
            vi = next((f for f in parent_vtts if ".vi." in f), parent_vtts[0])
            dest = os.path.join(work_dir, "subtitle.vi.vtt")
            shutil.copy(vi, dest)
            existing_vtts = [dest]
            print(f"-> Dung phu de san co: {vi}")

    if existing_vtts:
        vtt_path = next((f for f in existing_vtts if ".vi." in f), existing_vtts[0])
        print(f"-> Phu de: {vtt_path}")
    else:
        sub_cmd = [
            "yt-dlp",
            "--write-subs", "--write-auto-subs",
            "--sub-lang", "vi,en",
            "--skip-download",
            "-o", os.path.join(work_dir, "subtitle.%(ext)s"),
            url,
        ]
        try:
            subprocess.run(sub_cmd, check=True)
        except subprocess.CalledProcessError:
            fallback = glob.glob("*.vtt")
            if fallback:
                vtt_path = next((f for f in fallback if ".vi." in f), fallback[0])
                print(f"-> Loi 429, dung phu de: {vtt_path}")
                return vtt_path, os.path.join(work_dir, "video_nosound.mp4")
            raise
        existing_vtts = glob.glob(os.path.join(work_dir, "subtitle*.vtt"))
        vtt_path = next((f for f in existing_vtts if ".vi." in f), existing_vtts[0])

    # --- Video (không có âm thanh) ---
    video_path = os.path.join(work_dir, "video_nosound.mp4")
    old_video  = os.path.join("dubbing_workspace_gpu", "video_nosound.mp4")
    if not (os.path.exists(video_path) and os.path.getsize(video_path) > 100_000):
        if os.path.exists(old_video) and os.path.getsize(old_video) > 100_000:
            shutil.copy(old_video, video_path)
            print(f"-> Sao chep video cu: {video_path}")
        else:
            subprocess.run([
                "yt-dlp", "-f", "bestvideo[ext=mp4]/bestvideo",
                "-o", video_path, url,
            ], check=True)

    return vtt_path, video_path


def extract_speaker_wav(video_path, work_dir):
    """
    Trích xuất đoạn audio ngắn từ video gốc để dùng làm giọng tham chiếu
    cho voice cloning của XTTS v2.
    """
    speaker_wav = os.path.join(work_dir, "speaker_reference.wav")
    if os.path.exists(speaker_wav):
        print(f"-> Dung mau giong san co: {speaker_wav}")
        return speaker_wav

    # Tải audio gốc của video (nếu chưa có)
    audio_raw = os.path.join(work_dir, "original_audio.mp3")
    if not os.path.exists(audio_raw):
        print("Dang tai audio goc tu YouTube de lay mau giong...")
        subprocess.run([
            "yt-dlp", "-f", "bestaudio",
            "--extract-audio", "--audio-format", "mp3",
            "-o", audio_raw,
            # Lấy URL từ video_path metadata hoặc dùng DEFAULT_URL
        ] + ([sys.argv[1]] if len(sys.argv) > 1 else [DEFAULT_URL]), check=True)

    # Cắt đoạn ngắn làm speaker reference
    print(f"Trich xuat mau giong: {SPEAKER_CLIP_START}s - {SPEAKER_CLIP_START+SPEAKER_CLIP_DUR}s")
    subprocess.run([
        "ffmpeg", "-y",
        "-i", audio_raw,
        "-ss", str(SPEAKER_CLIP_START),
        "-t",  str(SPEAKER_CLIP_DUR),
        "-ar", "22050",          # XTTS yêu cầu 22050 Hz
        "-ac", "1",              # Mono
        speaker_wav,
    ], check=True)
    print(f"-> Mau giong: {speaker_wav}")
    return speaker_wav


def generate_speech_xtts(cues, work_dir, speaker_wav):
    """
    Bước 2: Sinh giọng lồng tiếng bằng XTTS v2 trên GPU.
    Dùng voice cloning từ speaker_wav để giọng giống video gốc.
    """
    print("\n--- [BUOC 2] Khoi tao XTTS v2 tren GPU ---")
    from TTS.api import TTS
    import torch

    device = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"-> Device: {device.upper()}")

    # Load model XTTS v2 (tự tải ~1.8GB lần đầu, cache tại ~/.local/share/tts)
    print("Dang load XTTS v2 model (lan dau co the mat 2-5 phut de tai)...")
    tts = TTS("tts_models/multilingual/multi-dataset/xtts_v2").to(device)
    print("-> XTTS v2 da san sang!")

    from deep_translator import GoogleTranslator
    translator = None
    # Nếu phụ đề không phải tiếng Việt → dịch trước
    # (kiểm tra khi gọi hàm)

    audio_files = []
    total = len(cues)
    print(f"Bat dau sinh {total} cau phu de bang XTTS v2 (voice cloning)...")

    for idx, cue in enumerate(cues):
        text = clean_text(cue.text)
        if not text:
            audio_files.append((cue, None))
            continue

        # Dịch nếu cần
        if translator:
            try:
                text = clean_text(translator.translate(text))
            except Exception:
                pass

        if not text:
            audio_files.append((cue, None))
            continue

        out_wav = os.path.join(work_dir, f"sub_{idx:04d}.wav")
        try:
            tts.tts_to_file(
                text=text,
                speaker_wav=speaker_wav,
                language=LANGUAGE,
                file_path=out_wav,
            )
            audio_files.append((cue, out_wav))
        except Exception as e:
            print(f"  [Canh bao] Loi cau {idx}: {e}")
            audio_files.append((cue, None))

        if (idx + 1) % 20 == 0 or (idx + 1) == total:
            pct = (idx + 1) / total * 100
            print(f"  Tien do: {idx+1}/{total} cau ({pct:.1f}%)")

    return audio_files


def get_audio_duration(file_path):
    """Lấy độ dài file audio bằng ffprobe."""
    cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        file_path,
    ]
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         text=True, check=True)
    return float(res.stdout.strip())


def process_and_merge_audio(audio_files, work_dir):
    """Bước 3: Đồng bộ timing và ghép audio bằng FFmpeg."""
    print("\n--- [BUOC 3] Dong bo timing & Ghep audio ---")
    filter_parts = []
    input_labels = []
    input_idx = 0
    current_time = 0.0
    input_files = []

    for idx, (cue, audio_file) in enumerate(audio_files):
        if not audio_file or not os.path.exists(audio_file):
            continue

        start  = timestamp_to_seconds(cue.start)
        end    = timestamp_to_seconds(cue.end)
        dur_allowed = max(end - start, 0.5)
        dur_actual  = get_audio_duration(audio_file)

        # Thêm khoảng im lặng nếu cần
        if start > current_time + 0.05:
            silence = start - current_time
            filter_parts.append(
                f"anullsrc=r=24000:cl=mono,atrim=duration={silence:.3f}[s{input_idx}];"
            )
            input_labels.append(f"[s{input_idx}]")
            input_idx += 1
            current_time = start

        # Tăng tốc nếu quá dài so với subtitle window
        tempo = dur_actual / dur_allowed
        file_label = len(input_files)
        input_files.append(audio_file)

        if tempo > 1.05:
            tempo_clamped = min(tempo, 2.0)
            filter_parts.append(
                f"[{file_label}:a]atempo={tempo_clamped:.3f}[a{input_idx}];"
            )
            input_labels.append(f"[a{input_idx}]")
            current_time += dur_actual / tempo_clamped
        else:
            input_labels.append(f"[{file_label}:a]")
            current_time += dur_actual

        input_idx += 1

    if not input_labels:
        raise RuntimeError("Khong co audio nao de ghep!")

    n = len(input_labels)
    concat_filter = (
        "".join(filter_parts)
        + "".join(input_labels)
        + f"concat=n={n}:v=0:a=1[aout]"
    )

    output_audio = os.path.join(work_dir, "dubbed_voice_xtts.mp3")
    ffmpeg_cmd = ["ffmpeg", "-y"]
    for f in input_files:
        ffmpeg_cmd += ["-i", f]
    ffmpeg_cmd += [
        "-filter_complex", concat_filter,
        "-map", "[aout]",
        "-c:a", "libmp3lame", "-b:a", "192k",
        output_audio,
    ]

    print("Dang tong hop audio hoan chinh bang FFmpeg...")
    subprocess.run(ffmpeg_cmd, check=True)
    return output_audio


def merge_video_and_audio(video_path, audio_path, output_path):
    """Bước 4: Ghép audio lồng tiếng vào video."""
    print("\n--- [BUOC 4] Ghep Audio vao Video ---")
    subprocess.run([
        "ffmpeg", "-y",
        "-i", video_path,
        "-i", audio_path,
        "-c:v", "copy",
        "-c:a", "aac",
        "-shortest",
        output_path,
    ], check=True)
    print(f"\nHOAN THANH! Video XTTS: {os.path.abspath(output_path)}")


def main():
    url = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_URL

    print("=" * 60)
    print(" HE THONG LONG TIENG VIDEO - XTTS v2 + VOICE CLONING (GPU)")
    print("=" * 60)
    print(f"URL     : {url}")
    print(f"Ngon ngu: {LANGUAGE}")
    print(f"Work dir: {WORK_DIR}")

    # 1. Tải assets
    vtt_path, video_path = download_assets(url, WORK_DIR)

    # 2. Trích xuất mẫu giọng để clone
    speaker_wav = extract_speaker_wav(video_path, WORK_DIR)

    # 3. Đọc phụ đề
    cues = list(webvtt.read(vtt_path))
    print(f"\nDoc duoc {len(cues)} cau phu de tu: {vtt_path}")

    # Nếu phụ đề tiếng Anh → bật dịch tự động
    is_english = ".en." in vtt_path and ".vi." not in vtt_path
    # (bộ dịch sẽ được kích hoạt trong generate_speech_xtts nếu cần)

    # 4. Sinh giọng XTTS v2
    audio_files = generate_speech_xtts(cues, WORK_DIR, speaker_wav)

    # 5. Ghép audio
    dubbed_audio = process_and_merge_audio(audio_files, WORK_DIR)

    # 6. Ghép vào video
    merge_video_and_audio(video_path, dubbed_audio, OUTPUT_FINAL)


if __name__ == "__main__":
    main()
