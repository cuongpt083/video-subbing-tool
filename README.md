# Auto Dubbing YouTube (GPU local)

`auto_dubbing_gpu.py` tải video và phụ đề từ YouTube, dịch khi cần, sau đó lồng tiếng Việt và xuất video mới. Phiên bản hiện tại dùng **VieNeu-TTS v3 Turbo chạy local GPU** theo mặc định, với giọng nam `Phạm Tuyên`.

Điểm quan trọng của pipeline này:

- Ưu tiên phụ đề do kênh YouTube tự cung cấp.
- Nếu chỉ có auto-caption, dùng **TTML** thay vì VTT để tránh các cue rolling/chồng lấn gây đọc lặp.
- Không cần API TTS; VieNeu chạy trên GPU NVIDIA cục bộ.

## Yêu cầu

- Windows, Python 3.11 và GPU NVIDIA có CUDA.
- `ffmpeg` và `yt-dlp` có trong `PATH`.
- Khuyến nghị cài Node.js LTS để `yt-dlp` xử lý YouTube ổn định hơn.
- Công cụ quản lý môi trường [`uv`](https://docs.astral.sh/uv/).

Kiểm tra nhanh:

```powershell
ffmpeg -version
yt-dlp --version
nvidia-smi
```

## Cài đặt lần đầu

Tại thư mục dự án, tạo môi trường riêng cho VieNeu:

```powershell
uv venv .venv-vieneu --python python3.11
uv pip install --python .\.venv-vieneu\Scripts\python.exe torch==2.8.0 torchaudio==2.8.0 --index-url https://download.pytorch.org/whl/cu128
uv pip install --python .\.venv-vieneu\Scripts\python.exe transformers==4.57.6 vieneu webvtt-py deep-translator
```

Lệnh đầu tiên sử dụng bản PyTorch CUDA. Không thay bằng bản PyTorch CPU nếu bạn muốn tổng hợp giọng trên GPU.

Lần chạy VieNeu đầu tiên có thể tải model về máy; các lần sau sẽ dùng cache cục bộ.

## Chạy nhanh

Chạy bằng launcher đi kèm để luôn dùng đúng môi trường VieNeu:

```powershell
.\run_vieneu.bat "https://www.youtube.com/watch?v=VIDEO_ID"
```

Video hoàn chỉnh được tạo ở:

```text
video_dubbed_gpu_output.mp4
```

Thư mục làm việc tạm/thành phần trung gian là `dubbing_workspace_gpu`.

## Chọn giọng và phong cách đọc

Mặc định là giọng nam `Phạm Tuyên` với phong cách `tu_nhien`:

```powershell
.\run_vieneu.bat "https://www.youtube.com/watch?v=VIDEO_ID"
```

Có thể chỉ định lại giọng và phong cách:

```powershell
.\run_vieneu.bat --vieneu-voice "Phạm Tuyên" --vieneu-style tin_tuc "https://www.youtube.com/watch?v=VIDEO_ID"
```

Các phong cách hỗ trợ: `tu_nhien`, `tin_tuc`, `doc_truyen`.

Để quay về engine Piper cũ (nếu môi trường/model Piper đã được cài), dùng:

```powershell
.\run_vieneu.bat --tts-engine piper "https://www.youtube.com/watch?v=VIDEO_ID"
```

## Phụ đề YouTube và cue chồng lấn

Script thử tải theo thứ tự sau:

1. Phụ đề thường (manual) tiếng Việt, rồi tiếng Anh — định dạng VTT.
2. Nếu không có manual subtitle, auto-caption tiếng Việt/Anh — định dạng TTML.

TTML giữ từng cue lời thoại theo thời gian thực và tránh các cue rolling/repeated thường gặp trong auto VTT. Các file `subtitle.auto*.vtt` cũ không được dùng làm nguồn đầu vào nữa.

Nếu cần tải lại subtitle sau khi pipeline bị dừng, hãy xoá các file subtitle trong `dubbing_workspace_gpu` rồi chạy lại.

## An toàn dung lượng khi ghép audio

Audio trung gian là WAV PCM nên không nén. Pipeline ghép tối đa 80 cue mỗi batch để không vượt giới hạn command line của Windows.

Mỗi batch hiện có hai lớp bảo vệ:

- Timeline bắt đầu tại cue đầu tiên của batch, không thêm lại khoảng lặng từ đầu video.
- FFmpeg có giới hạn thời lượng đầu ra theo phạm vi timing của batch cộng 2 giây. Đây là van an toàn cho `anullsrc`, vốn là nguồn im lặng vô hạn nếu không được giới hạn.

Nếu gặp `No space left on device`, dừng script, kiểm tra file lớn nhất trong `dubbing_workspace_gpu`, rồi xoá riêng batch lỗi. Nếu xoá bằng File Explorer, hãy làm trống Recycle Bin để dung lượng thực sự được giải phóng.

## Chạy lại sau khi bị gián đoạn

Video và subtitle trong `dubbing_workspace_gpu` được tái sử dụng, nên thường không cần tải lại từ YouTube.

Tuy nhiên, **script chưa hỗ trợ resume TTS an toàn**: VieNeu sẽ tạo lại các file `sub_*.wav` khi chạy lại để tránh dùng nhầm audio cũ thuộc subtitle, giọng hoặc style khác. Các file `batch_*.wav` chỉ là trung gian và không phải checkpoint đáng tin cậy.

Sau khi đã xoá batch lỗi, chạy lại bằng lệnh thông thường:

```powershell
.\run_vieneu.bat "https://www.youtube.com/watch?v=VIDEO_ID"
```

## Cookie YouTube (tuỳ chọn)

Với video công khai, hãy thử chạy không dùng cookie trước. Khi YouTube giới hạn tải phụ đề (ví dụ HTTP 429), dùng file cookie Netscape `.txt` đã export từ trình duyệt:

```powershell
.\run_vieneu.bat --cookies ".\www.youtube.com_cookies.txt" "https://www.youtube.com/watch?v=VIDEO_ID"
```

Không đưa file cookie vào Git hoặc chia sẻ nó: cookie có thể chứa phiên đăng nhập. Mẫu `*_cookies.txt` đã được bỏ qua trong `.gitignore`.

Có thể đọc cookie trực tiếp từ trình duyệt bằng `--cookies-from-browser edge`, nhưng trên Windows việc giải mã DPAPI đôi khi lỗi. Khi gặp lỗi đó, dùng `--cookies FILE` như ví dụ trên. Hai tuỳ chọn này không thể dùng cùng lúc.

Script cũng thêm khoảng nghỉ và retry khi tải subtitle; nếu vẫn bị HTTP 429, chờ một lúc rồi thử lại, hoặc kiểm tra cookie còn hiệu lực.

## Các tuỳ chọn thường dùng

```powershell
# Xem toàn bộ tham số
.\run_vieneu.bat --help

# Dùng cookie file và phong cách đọc tự nhiên
.\run_vieneu.bat --cookies ".\www.youtube.com_cookies.txt" --vieneu-style tu_nhien "https://www.youtube.com/watch?v=VIDEO_ID"

```

## Khắc phục lỗi phổ biến

| Triệu chứng | Cách xử lý |
| --- | --- |
| `No supported JavaScript runtime` | Cài Node.js LTS và bảo đảm `node` nằm trong `PATH`, sau đó chạy lại. |
| `HTTP Error 429: Too Many Requests` | Chờ rồi thử lại; nếu cần, dùng `--cookies` với file cookie Netscape còn hiệu lực. |
| `Failed to decrypt with DPAPI` | Không dùng `--cookies-from-browser`; export cookie `.txt` rồi dùng `--cookies FILE`. |
| Không có subtitle manual | Đây là bình thường: script tự chuyển sang auto-caption TTML. |
| `VieNeu` không được tìm thấy | Chạy bằng `run_vieneu.bat` hoặc cài lại các package vào `.venv-vieneu`. |
| VieNeu không dùng GPU | Kiểm tra `nvidia-smi` và chắc rằng đã cài `torch`/`torchaudio` từ index CUDA ở phần cài đặt. |
| `No space left on device` khi tạo `batch_*.wav` | Dừng script, xoá batch lỗi và kiểm tra Recycle Bin. Phiên bản hiện tại đã đặt giới hạn thời lượng an toàn cho mỗi batch. |

## Kiểm tra sau khi thay đổi mã

```powershell
python -m unittest discover -s tests -v
python -m py_compile .\auto_dubbing_gpu.py
.\run_vieneu.bat --help
```

## Các file liên quan

| File | Mục đích |
| --- | --- |
| `auto_dubbing_gpu.py` | Pipeline chính: tải video/subtitle, VieNeu/Piper TTS và ghép video. |
| `run_vieneu.bat` | Launcher Windows dùng `.venv-vieneu`. |
| `requirements-vieneu.txt` | Danh sách dependency của môi trường VieNeu. |
| `tests/test_auto_dubbing_gpu.py` | Test parser TTML, tải subtitle, chọn TTS engine và giới hạn thời lượng batch. |
