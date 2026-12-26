# LinguaRead — Web học tiếng Anh & luyện đọc

Ứng dụng web full-stack giúp giáo viên tải lên bài giảng (PDF, Word `.docx`, `.txt`, `.md`) kèm file âm thanh hướng dẫn đọc (`MP3`, `WAV`, `M4A`, `OGG`) để học sinh xem bài, nghe phát âm, điều chỉnh tốc độ và lặp đoạn A–B ngay trên trình duyệt.

## Tài khoản dùng thử có sẵn

| Vai trò | Email | Mật khẩu |
| --- | --- | --- |
| **Giáo viên** | `teacher@linguaread.vn` | `teacher123` |
| **Học sinh** | `student@linguaread.vn` | `student123` |

*(Ngoài ra bạn có thể tự đăng ký tài khoản mới trực tiếp trên màn hình đăng nhập.)*

## Tính năng chính

- **Phân quyền Giáo viên / Học sinh**:
  - Giáo viên: tạo, chỉnh sửa, thay thế/gỡ file, xóa bài giảng và xem thống kê lượt hoàn thành.
  - Học sinh: tìm kiếm/lọc bài học theo trình độ & chủ đề, xem tài liệu, luyện nghe, lưu ghi chú cá nhân và đánh dấu hoàn thành bài.
- **Trình đọc tài liệu linh hoạt**:
  - Hỗ trợ xem trực tiếp **PDF gốc** hoặc chuyển sang **Chế độ văn bản** (chỉnh cỡ chữ `A-` / `A+`).
  - Tự động trích xuất nội dung có định dạng (tiêu đề, in đậm/nghiêng, bảng) từ file **Word (`.docx`)**, `.txt`, `.md`.
- **Trình luyện nghe chuyên sâu**:
  - Điều chỉnh tốc độ đọc: `0.5x`, `0.75x`, `0.9x`, `1x`, `1.25x`, `1.5x` (giữ nguyên cao độ giọng nói).
  - **Lặp đoạn A–B** trực quan trên thanh tiến trình, hoặc **Lặp toàn bài**.
  - Phím tắt nhanh: `Space` (phát/dừng), `←`/`→` (tua 5s), `A` (đặt điểm A), `B` (đặt điểm B), `L` (bật/tắt lặp A–B).
  - Công cụ phụ **Đọc mẫu tiếng Anh (TTS trình duyệt)** cho các câu văn bản/ghi chú.

## Cách chạy trên máy

Yêu cầu **Python 3.10+** và các thư viện trong `requirements.txt` (`aiohttp`, `pymupdf`):

```powershell
python -m pip install -r requirements.txt
python run.py
```

Sau đó mở trình duyệt tại: `http://127.0.0.1:8000`

*(Dùng biến môi trường `HOST` và `PORT` nếu muốn đổi địa chỉ hoặc cổng.)*

## Chạy kiểm thử tự động

```powershell
python -m unittest discover -s tests -v
```

## Cấu trúc thư mục

```text
english-learning-hub/
├── run.py                  # Điểm khởi chạy server aiohttp
├── requirements.txt        # Phụ thuộc Python
├── backend/
│   ├── db.py               # SQLite schema & quản lý đường dẫn file
│   ├── auth.py             # PBKDF2 password hash, session cookie, phân quyền
│   ├── parsers.py          # Trích xuất PDF, DOCX, TXT/MD (đã escape HTML chống XSS)
│   ├── seed.py             # Dữ liệu mẫu 2 bài học + file thật
│   └── server.py           # REST API, multipart upload, HTTP Range audio streaming
├── static/
│   ├── index.html          # Giao diện tiếng Việt
│   ├── styles.css          # Thiết kế responsive
│   └── app.js              # Logic SPA, trình phát audio A–B, TTS, modal upload
├── tests/
│   └── test_api.py         # Bộ kiểm thử API end-to-end
├── data/                   # Cơ sở dữ liệu SQLite (tự tạo khi chạy)
└── uploads/                # File bài giảng, audio, hướng dẫn đọc đã tải lên
```

## Gợi ý triển khai lên mạng (Deploy)

- **Render / Railway / Fly.io**: Cấu hình lệnh chạy `python run.py`, đặt `HOST=0.0.0.0` và `PORT` theo nền tảng cung cấp; gắn ổ đĩa bền vững (Persistent Disk/Volume) cho hai thư mục `data/` và `uploads/`.
- **VPS (Ubuntu + Nginx)**: Chạy `python run.py` qua `systemd` và đặt Nginx làm reverse proxy có bật `client_max_body_size 55M;` cùng chứng chỉ HTTPS (Let's Encrypt).
