"""
auto_dubbing_f5tts.py
Lon tieng video tu dong bang F5-TTS (voice cloning zero-shot, GPU).
Khong can Microsoft C++ Build Tools.

Chay trong moi truong Python 3.11:
    .\tts_env\Scripts\python.exe auto_dubbing_f5tts.py [YouTube_URL]
"""

import os
import sys
import subprocess
import glob
import re
import urllib.request
import shutil
import tempfile
import time

# Dam bao xuat Unicode (tieng Viet) tren console Windows khong bi loi CP1252
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

# ==============================================================
# CAU HINH
# ==============================================================
DEFAULT_URL         = "https://www.youtube.com/watch?v=k4FrxyDibyc"
WORK_DIR            = "dubbing_workspace_f5tts"
OUTPUT_FINAL        = "video_dubbed_f5tts_output.mp4"
LANGUAGE            = "vi"                # Ngon ngu dau ra

# Thoi diem trich xuat mau giong tu video goc (giay)
SPEAKER_CLIP_START  = 30                  # Bat dau lay mau giong tu giay thu 30
SPEAKER_CLIP_DUR    = 10                  # Do dai mau giong (6-12s la tot nhat)

# Van ban mau ung voi doan audio tham chieu
# -> De trong "" de F5-TTS tu dong nhan dang (WhisperX)
SPEAKER_REF_TEXT    = ""

# F5-TTS model: "F5TTS_v1_Base" | "F5TTS_v1_Small" | "F5TTS_Base" | "E2TTS_Base"
F5_MODEL            = "F5TTS_v1_Base"

# So buoc diffusion (nfe_step). Mac dinh 32, giam xuong 16 hoac 8 se nhanh hon
# nhung co the giam nhe chat luong giong.
NFE_STEP            = 16

# Toc do phat lai audio sinh ra. speed > 1.0 se ngan hon, < 1.0 se dai hon.
INFER_SPEED         = 1.0

# Whisper model cho ASR tu dong (reference audio transcription).
# whisper-large-v3-turbo mac dinh cua F5-TTS ~1.6GB, rat ton RAM.
# openai/whisper-base chi ~74MB, phu hop hon voi may it RAM.
WHISPER_MODEL       = "openai/whisper-base"
# ==============================================================


def timestamp_to_seconds(ts):
    parts = ts.split(":")
    if len(parts) == 3:
        h, m, s = parts
    elif len(parts) == 2:
        h, m, s = 0, *parts
    else:
        return 0.0
    return float(h) * 3600 + float(m) * 60 + float(s)


def clean_text(text):
    """Lam sach the HTML va ky tu khong hop le."""
    t = re.sub(r"<[^>]+>", "", text)
    vi_chars = (
        r"a-zA-Z0-9\s,\.\!\?"
        r"àáảãạăắằẳẵặâấầẩẫậèéẻẽẹêếềểễệđìíỉĩịòóỏõọôốồổỗộơớờởỡợùúủũụưứừửữựỳýỷỹỵ"
        r"ÀÁẢÃẠĂẮẰẲẴẶÂẤẦẨẪẬÈÉẺẼẸÊẾỀỂỄỆĐÌÍỈĨỊÒÓỎÕỌÔỐỒỔỖỘƠỚỜỞỠỢÙÚỦŨỤƯỨỪỬỮỰỲÝỶỸỴ"
    )
    t = re.sub(rf"[^{vi_chars}]", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    if not re.search(r"[\w\d]", t):
        return ""
    return t


def download_assets(url, work_dir):
    """Buoc 1: Tai video + phu de bang yt-dlp."""
    os.makedirs(work_dir, exist_ok=True)
    print("\n--- [BUOC 1] Kiem tra & Tai Subtitle/Video ---")

    # --- Phu de ---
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
            "yt-dlp", "--write-subs", "--write-auto-subs",
            "--sub-lang", "vi,en", "--skip-download",
            "-o", os.path.join(work_dir, "subtitle.%(ext)s"), url,
        ]
        try:
            subprocess.run(sub_cmd, check=True)
        except subprocess.CalledProcessError:
            fallback = glob.glob("*.vtt")
            if fallback:
                vtt_path = next((f for f in fallback if ".vi." in f), fallback[0])
                return vtt_path, os.path.join(work_dir, "video_nosound.mp4")
            raise
        existing_vtts = glob.glob(os.path.join(work_dir, "subtitle*.vtt"))
        vtt_path = next((f for f in existing_vtts if ".vi." in f), existing_vtts[0])

    # --- Video (khong co am thanh de ghep lai sau) ---
    video_path = os.path.join(work_dir, "video_nosound.mp4")
    for old_ws in ["dubbing_workspace_gpu", "dubbing_workspace_xtts", "dubbing_workspace"]:
        old_v = os.path.join(old_ws, "video_nosound.mp4")
        if os.path.exists(old_v) and os.path.getsize(old_v) > 100_000:
            shutil.copy(old_v, video_path)
            print(f"-> Sao chep video cu: {video_path}")
            break
    else:
        if not (os.path.exists(video_path) and os.path.getsize(video_path) > 100_000):
            subprocess.run([
                "yt-dlp", "-f", "bestvideo[ext=mp4]/bestvideo",
                "-o", video_path, url,
            ], check=True)

    return vtt_path, video_path


def extract_speaker_wav(work_dir, url):
    """
    Trich xuat doan audio ngan tu video goc de dung lam giong tham chieu
    cho F5-TTS zero-shot voice cloning.
    """
    speaker_wav = os.path.join(work_dir, "speaker_reference.wav")
    if os.path.exists(speaker_wav):
        print(f"-> Dung mau giong san co: {speaker_wav}")
        return speaker_wav

    # Uu tien lay audio tu workspace cu neu co
    for old_ws in ["dubbing_workspace_xtts", "dubbing_workspace_gpu", "dubbing_workspace"]:
        old_ref = os.path.join(old_ws, "speaker_reference.wav")
        if os.path.exists(old_ref):
            shutil.copy(old_ref, speaker_wav)
            print(f"-> Sao chep mau giong tu workspace cu: {speaker_wav}")
            return speaker_wav

    # Tai audio goc tu YouTube
    audio_raw = os.path.join(work_dir, "original_audio.%(ext)s")
    audio_mp3 = os.path.join(work_dir, "original_audio.mp3")
    if not os.path.exists(audio_mp3):
        print("Dang tai audio goc de lay mau giong...")
        subprocess.run([
            "yt-dlp", "-f", "bestaudio",
            "--extract-audio", "--audio-format", "mp3",
            "-o", audio_raw, url,
        ], check=True)

    # Cat doan ngan lam speaker reference
    print(f"Trich xuat mau giong: {SPEAKER_CLIP_START}s - {SPEAKER_CLIP_START+SPEAKER_CLIP_DUR}s")
    subprocess.run([
        "ffmpeg", "-y",
        "-i", audio_mp3,
        "-ss", str(SPEAKER_CLIP_START),
        "-t", str(SPEAKER_CLIP_DUR),
        "-ar", "24000",   # F5-TTS yeu cau 24000 Hz
        "-ac", "1",       # Mono
        speaker_wav,
    ], check=True)
    print(f"-> Mau giong: {speaker_wav}")
    return speaker_wav


def generate_speech_f5tts(cues, work_dir, speaker_wav, is_vietnamese=True):
    """
    Buoc 2: Sinh giong long tieng bang F5-TTS tren GPU.
    Su dung zero-shot voice cloning tu speaker_wav.
    """
    print("\n--- [BUOC 2] Khoi tao F5-TTS tren GPU ---")

    from f5_tts.api import F5TTS
    import torch

    # ------------------------------------------------------------------
    # PATCH: load F5-TTS checkpoint vao CPU truoc, sau do chuyen len GPU.
    # Loi goc tren Windows:
    #   RuntimeError: Attempted to access the data pointer on an invalid python storage
    #   OSError: The paging file is too small for this operation to complete (os error 1455)
    # Nguyen nhan: safetensors load_file(device='cuda') doi hoi commit bo nho ao (paging file)
    # qua lon khi file checkpoint ~1.3GB. Load tren CPU roi .to(device) se trainh duoc.
    # ------------------------------------------------------------------
    import f5_tts.infer.utils_infer as _utils_infer
    from safetensors.torch import load_file as _st_load_file

    def _ensure_pt_checkpoint(safetensors_path):
        """Chuyen checkpoint .safetensors sang .pt de trainh mmap/paging file tren Windows."""
        pt_path = safetensors_path.rsplit(".", 1)[0] + ".pt"
        if os.path.exists(pt_path):
            return pt_path
        if os.path.exists(safetensors_path):
            print("  -> Chuyen doi checkpoint sang .pt de load on dinh hon (Windows)...")
            st = _st_load_file(safetensors_path, device="cpu")
            torch.save({"ema_model_state_dict": st}, pt_path)
            del st
            torch.cuda.empty_cache()
            print(f"  -> Da tao {pt_path}")
        return pt_path

    def _patched_load_checkpoint(model, ckpt_path, device, dtype=None, use_ema=True):
        if dtype is not None:
            model = model.to(dtype)

        # Neu la safetensors, uu tien dung .pt da convert (neu co)
        if ckpt_path.endswith(".safetensors"):
            pt_path = _ensure_pt_checkpoint(ckpt_path)
            if os.path.exists(pt_path):
                ckpt_path = pt_path

        ckpt_type = ckpt_path.split(".")[-1]
        if ckpt_type == "safetensors":
            checkpoint = _st_load_file(ckpt_path, device="cpu")
        else:
            checkpoint = torch.load(ckpt_path, map_location="cpu", weights_only=False)

        if use_ema:
            if ckpt_type == "safetensors":
                checkpoint = {"ema_model_state_dict": checkpoint}
            checkpoint["model_state_dict"] = {
                k.replace("ema_model.", ""): v
                for k, v in checkpoint["ema_model_state_dict"].items()
                if k not in ["initted", "step"]
            }
            # patch backward compatibility
            for key in ["mel_spec.mel_stft.mel_scale.fb", "mel_spec.mel_stft.spectrogram.window"]:
                if key in checkpoint["model_state_dict"]:
                    del checkpoint["model_state_dict"][key]
            model.load_state_dict(checkpoint["model_state_dict"])
        else:
            if ckpt_type == "safetensors":
                checkpoint = {"model_state_dict": checkpoint}
            model.load_state_dict(checkpoint["model_state_dict"])

        del checkpoint
        torch.cuda.empty_cache()
        return model.to(device)

    _utils_infer.load_checkpoint = _patched_load_checkpoint
    # ------------------------------------------------------------------

    device = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"-> Device: {device.upper()}")
    if device == "cuda":
        print(f"-> GPU: {torch.cuda.get_device_name(0)}")

    # Load F5-TTS (tu dong tai model ~1.2GB lan dau, cache tai ~/.cache/huggingface)
    print(f"Dang load {F5_MODEL} model (lan dau mat 2-3 phut de tai)...")
    tts = F5TTS(model=F5_MODEL, device=device)
    print(f"-> {F5_MODEL} da san sang!")

    # Tu dong nhan dang van ban mau giong tham chieu (1 lan duy nhat)
    ref_text = SPEAKER_REF_TEXT
    if not ref_text:
        print("-> Tu dong nhan dang van ban mau giong tham chieu (Whisper)...")
        try:
            ref_text = _transcribe_ref_audio(speaker_wav, WHISPER_MODEL, language=LANGUAGE)
            print(f"-> Ref text: {ref_text}")
        except Exception as e:
            print(f"[Canh bao] Khong the nhan dang mau giong: {e}")
            print("-> Hay cung cap SPEAKER_REF_TEXT trong script hoac kiem tra RAM/Virtual Memory.")

    # Dich neu can
    translator = None
    if not is_vietnamese:
        from deep_translator import GoogleTranslator
        translator = GoogleTranslator(source="auto", target="vi")
        print("-> Da bat dich tu dong sang tieng Viet")

    audio_files = []
    total = len(cues)
    print(f"Bat dau sinh {total} cau phu de bang F5-TTS (voice cloning)...")

    for idx, cue in enumerate(cues):
        text = clean_text(cue.text)
        if not text:
            audio_files.append((cue, None))
            continue

        # Dich neu can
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
            start_infer = time.time()
            wav, sr, _ = tts.infer(
                ref_file=speaker_wav,
                ref_text=ref_text,          # da nhan dang 1 lan truoc vong lap
                gen_text=text,
                file_wave=out_wav,
                speed=INFER_SPEED,
                nfe_step=NFE_STEP,
            )
            infer_time = time.time() - start_infer
            audio_files.append((cue, out_wav))
            if (idx + 1) % 10 == 0:
                print(f"  -> Cau {idx} mat {infer_time:.2f}s")
        except Exception as e:
            print(f"  [Canh bao] Loi cau {idx}: {e}")
            audio_files.append((cue, None))

        if (idx + 1) % 20 == 0 or (idx + 1) == total:
            pct = (idx + 1) / total * 100
            print(f"  Tien do: {idx+1}/{total} cau ({pct:.1f}%)")

    return audio_files


def get_audio_duration(path):
    """Lay do dai audio bang ffprobe."""
    res = subprocess.run([
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        path,
    ], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True)
    return float(res.stdout.strip())


def process_and_merge_audio(audio_files, work_dir):
    """Buoc 3: Dong bo timing va ghep audio bang FFmpeg."""
    print("\n--- [BUOC 3] Dong bo timing & Ghep audio ---")

    filter_parts  = []
    input_labels  = []
    input_files   = []
    filter_idx    = 0
    current_time  = 0.0

    for idx, (cue, audio_file) in enumerate(audio_files):
        if not audio_file or not os.path.exists(audio_file):
            continue

        start       = timestamp_to_seconds(cue.start)
        end         = timestamp_to_seconds(cue.end)
        dur_allowed = max(end - start, 0.5)
        dur_actual  = get_audio_duration(audio_file)

        # Khoang im lang truoc cau nay
        if start > current_time + 0.05:
            silence = start - current_time
            filter_parts.append(
                f"anullsrc=r=24000:cl=mono,atrim=duration={silence:.3f}[s{filter_idx}];"
            )
            input_labels.append(f"[s{filter_idx}]")
            filter_idx += 1
            current_time = start

        file_label = len(input_files)
        input_files.append(audio_file)

        # Tang toc neu loi thoi
        tempo = dur_actual / dur_allowed
        if tempo > 1.05:
            tempo_clamped = min(tempo, 2.0)
            filter_parts.append(
                f"[{file_label}:a]atempo={tempo_clamped:.3f}[a{filter_idx}];"
            )
            input_labels.append(f"[a{filter_idx}]")
            current_time += dur_actual / tempo_clamped
        else:
            input_labels.append(f"[{file_label}:a]")
            current_time += dur_actual

        filter_idx += 1

    if not input_labels:
        raise RuntimeError("Khong co audio nao de ghep!")

    n              = len(input_labels)
    concat_filter  = (
        "".join(filter_parts)
        + "".join(input_labels)
        + f"concat=n={n}:v=0:a=1[aout]"
    )

    output_audio = os.path.join(work_dir, "dubbed_voice_f5tts.mp3")
    ffmpeg_cmd   = ["ffmpeg", "-y"]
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
    """Buoc 4: Ghep audio long tieng vao video goc."""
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
    print(f"\nHOAN THANH! Video F5-TTS: {os.path.abspath(output_path)}")


def _load_dotenv():
    """
    Load cac bien moi truong tu file .env (neu co) vao os.environ.
    Dung de thiet lap HF_TOKEN cho Hugging Face Hub ma khong can hard-code.
    """
    env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if not os.path.exists(env_path):
        return
    try:
        with open(env_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                key = key.strip()
                value = value.strip().strip('"').strip("'")
                if key and key not in os.environ:
                    os.environ[key] = value
        print(f"-> Da load moi truong tu: {env_path}")
    except Exception as e:
        print(f"[Canh bao] Khong doc duoc file .env: {e}")


def _transcribe_ref_audio(ref_path, model_name, language="vi"):
    """
    Nhan dang van ban tu audio mau giong tham chieu bang Whisper (transformers).
    Khong dung pipeline cua f5_tts de tranh loi torchcodec / memory.
    """
    import torch
    import torchaudio
    import soundfile as sf
    from transformers import WhisperProcessor, WhisperForConditionalGeneration

    print(f"  -> Load ASR model: {model_name}")
    processor = WhisperProcessor.from_pretrained(model_name)
    model = WhisperForConditionalGeneration.from_pretrained(model_name)
    model.eval()

    waveform, sr = sf.read(ref_path, dtype="float32")
    if waveform.ndim > 1:
        waveform = waveform.mean(-1)

    waveform = torch.from_numpy(waveform).unsqueeze(0)
    if sr != 16000:
        waveform = torchaudio.functional.resample(waveform, sr, 16000)
        sr = 16000

    input_features = processor(
        waveform.squeeze().numpy(),
        sampling_rate=sr,
        return_tensors="pt",
    ).input_features

    forced_decoder_ids = processor.get_decoder_prompt_ids(language=language, task="transcribe")
    with torch.no_grad():
        predicted_ids = model.generate(input_features, forced_decoder_ids=forced_decoder_ids)

    transcription = processor.batch_decode(predicted_ids, skip_special_tokens=True)[0]
    del model, processor, input_features, predicted_ids
    torch.cuda.empty_cache()
    return transcription.strip()


def main():
    _load_dotenv()

    url = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_URL

    print("=" * 62)
    print(" HE THONG LONG TIENG VIDEO - F5-TTS VOICE CLONING (GPU)  ")
    print("=" * 62)
    print(f"URL     : {url}")
    print(f"Model   : {F5_MODEL}")
    print(f"Workdir : {WORK_DIR}")

    # 1. Tai assets
    vtt_path, video_path = download_assets(url, WORK_DIR)

    # 2. Trich xuat mau giong de clone
    speaker_wav = extract_speaker_wav(WORK_DIR, url)

    # 3. Doc phu de
    import webvtt
    cues = list(webvtt.read(vtt_path))
    print(f"\nDoc duoc {len(cues)} cau phu de tu: {vtt_path}")

    is_vietnamese = ".vi." in vtt_path and ".en." not in vtt_path

    # 4. Sinh giong F5-TTS
    audio_files = generate_speech_f5tts(cues, WORK_DIR, speaker_wav,
                                         is_vietnamese=is_vietnamese)

    # 5. Ghep audio
    dubbed_audio = process_and_merge_audio(audio_files, WORK_DIR)

    # 6. Ghep vao video
    merge_video_and_audio(video_path, dubbed_audio, OUTPUT_FINAL)


if __name__ == "__main__":
    main()
