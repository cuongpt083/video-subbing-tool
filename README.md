# Auto Dubbing - Tự động lồng tiếng video YouTube

Hệ thống tự động lồng tiếng video YouTube từ Tiếng Anh/Việt sử dụng nhiều engine TTS khác nhau.

## Các script

### 1. `auto_dubbing.py` — Edge-TTS (Microsoft)

- **Engine**: Microsoft Edge TTS
- **Giọng**: `vi-VN-NamMinhNeural` (nam) / `vi-VN-HoaiMyNeural` (nữ)
- **Dịch**: GoogleTranslator (tự động)
- **Đặc điểm**: Nhanh nhất, không cần GPU, không cần tải model
- **Hạn chế**: Chất lượng giọng tổng hợp, phụ thuộc Internet
- **Resume**: Hỗ trợ resume từ file `sub_*.mp3` đã có, retry 3 lần khi lỗi network

### 2. `auto_dubbing_gpu.py` — Piper TTS (Local GPU/CPU)

- **Engine**: Piper TTS với model ONNX
- **Model**: `vi_VN-25hours_single-low` (tiếng Việt)
- **GPU**: Tự động dùng CUDA nếu có, fallback về CPU
- **Đặc điểm**: Chạy local, không cần Internet sau khi tải model, riêng tư
- **Hạn chế**: Chất lượng giọng cơ bản, model tiếng Việt giới hạn
- **Batch merge**: Chia thành batch nhỏ để tránh lỗi command line quá dài (WinError 206)

### 3. `auto_dubbing_f5tts.py` — F5-TTS Voice Cloning (GPU)

- **Engine**: F5-TTS (Zero-shot voice cloning)
- **Model**: `F5TTS_v1_Base` / `F5TTS_v1_Small`
- **GPU**: Bắt buộc CUDA
- **Đặc điểm**: Clone giọng từ video gốc, chất lượng cao nhất
- **Hạn chế**: Chậm (diffusion model), cần GPU mạnh, tải model ~1.3GB
- **ASR**: Tự động nhận dạng reference audio bằng Whisper (`openai/whisper-base`)
- **Patch**: Load checkpoint trên CPU trước khi chuyển lên GPU để tránh lỗi paging file

### 4. `auto_dubbing_xtts.py` — XTTS Voice Cloning (Legacy)

- **Engine**: Coqui XTTS-v2
- **Đặc điểm**: Phiên bản thử nghiệm trước đây, không còn được duy trì

## Cách sử dụng

### Yêu cầu

- Python 3.11
- `yt-dlp`, `ffmpeg` (có trong PATH)
- `tts_env/` (virtual environment đã cài dependencies)

### Chạy

```bash
# Edge-TTS (nhanh, không cần GPU)
.\tts_env\Scripts\python.exe auto_dubbing.py [YouTube_URL]

# Piper TTS (local, GPU/CPU)
.\tts_env\Scripts\python.exe auto_dubbing_gpu.py [YouTube_URL]

# F5-TTS voice cloning (GPU, chất lượng cao)
.\tts_env\Scripts\python.exe auto_dubbing_f5tts.py [YouTube_URL]
```

### Cấu hình

Mỗi script có phần `# CẤU HÌNH` ở đầu, có thể chỉnh sửa:

- `DEFAULT_URL`: URL YouTube mặc định
- `WORK_DIR`: Thư mục làm việc
- `VOICE` / `F5_MODEL`: Giọng / model TTS
- `SPEAKER_REF_TEXT`: Text tham chiếu cho voice cloning (để trống để tự động nhận dạng)
- `WHISPER_MODEL`: Model Whisper cho ASR (mặc định `openai/whisper-base`)
- `NFE_STEP`: Số bước diffusion (mặc định 16, giảm xuống 8 để nhanh hơn)

### Biến môi trường

Tạo file `.env` trong thư mục script:

```
HF_TOKEN=hf_your_token_here
```

Để tăng rate limit khi tải model từ Hugging Face.

## Luồng xử lý chung

1. **Tải assets**: Tải phụ đề (.vtt) và video (không âm thanh) từ YouTube bằng `yt-dlp`
2. **Sinh giọng TTS**: Dịch (nếu cần) và tạo file audio cho từng câu phụ đề
3. **Ghép audio**: Căn chỉnh timing, thêm khoảng lặng, nối các file bằng `ffmpeg`
4. **Ghép video**: Ghép audio lồng tiếng vào video gốc

## Xử lý lỗi

- **Network error (Edge-TTS)**: Tự động retry 3 lần với exponential backoff, resume từ file đã có
- **Paging file (F5-TTS)**: Load checkpoint trên CPU trước, chuyển lên GPU sau
- **Command line too long (Piper)**: Chia batch merge, mỗi batch tối đa 80 files
- **Missing phoneme (Piper)**: Lọc bỏ số/dấu câu trước khi gửi cho Piper, skip câu lỗi