# Hướng dẫn đưa LinguaRead lên mạng chạy 24/7

Dự án đã được cấu hình sẵn **Dockerfile**, **railway.json**, **render.yaml** và biến môi trường **`STORAGE_DIR=/data`** để toàn bộ cơ sở dữ liệu SQLite (`data/`) và file bài giảng/video/audio (`uploads/`) nằm gọn trong **1 ổ lưu trữ bền vững duy nhất** (`/data`).

---

## Bước 1: Đưa mã nguồn lên GitHub

> **Lưu ý:** Không tải 2 thư mục `data/` và `uploads/` (chúng đã được liệt kê sẵn trong `.gitignore` và `.dockerignore`).

### Cách không cần cài Git (dễ nhất trên Windows)
1. Đăng nhập https://github.com và tạo repository mới tại https://github.com/new (chọn **Private** nếu muốn giữ riêng tư).
2. Bấm **uploading an existing file**, kéo thả các file/thư mục sau từ `english-learning-hub`:
   - `run.py`, `requirements.txt`, `Dockerfile`, `railway.json`, `render.yaml`, `.gitignore`, `.dockerignore`, `README.md`, `DEPLOY.md`
   - Thư mục `backend/` và `static/`
3. Bấm **Commit changes**.

### Cách dùng Git CLI (nếu đã cài Git)
```powershell
git init
git add .
git commit -m "Deploy LinguaRead"
git branch -M main
git remote add origin https://github.com/<ten-tai-khoan>/<ten-repo>.git
git push -u origin main
```

---

## Bước 2: Chọn nơi chạy server 24/7

### Phương án A — Railway (Khuyên dùng, dễ thiết lập nhất)
1. Đăng nhập https://railway.app bằng tài khoản GitHub.
2. Bấm **New Project → Deploy from GitHub repo** và chọn repo vừa tạo. Railway sẽ tự nhận `Dockerfile` và `railway.json`.
3. Mở dịch vụ vừa tạo → vào tab **Volumes** → **Add Volume** → đặt Mount Path là **`/data`**.
4. Vào tab **Variables**, thêm biến môi trường:
   - `STORAGE_DIR` = `/data`
   - *(Tùy chọn bảo mật — xem Bước 3 bên dưới)*: `TEACHER_INVITE_CODE`, `SEED_DEMO`, `ADMIN_EMAIL`, `ADMIN_PASSWORD`, `ADMIN_NAME`
5. Vào tab **Settings → Networking → Generate Domain** để lấy link HTTPS công khai (dạng `https://linguaread-xxx.up.railway.app`).

### Phương án B — Render
1. Đăng nhập https://dashboard.render.com → **New → Blueprint**.
2. Chọn repo GitHub — Render sẽ tự đọc file `render.yaml` và tạo sẵn dịch vụ + ổ đĩa `/data` (5 GB).
3. *(Lưu ý: tính năng Persistent Disk trên Render yêu cầu gói **Starter** trở lên để không bị mất tài khoản và video khi server khởi động lại.)*

### Phương án C — VPS Ubuntu + Docker + Caddy (tự động HTTPS)
Nếu bạn đã có VPS Ubuntu và tên miền riêng (ví dụ `hoc.tenmien.vn` trỏ về IP VPS):

```bash
# 1. Build Docker image
docker build -t linguaread .

# 2. Chạy container có gắn Volume bền vững /data
docker run -d --name linguaread --restart unless-stopped \
  -p 127.0.0.1:8000:8000 \
  -v linguaread_data:/data \
  -e STORAGE_DIR=/data \
  -e SEED_DEMO=0 \
  -e ADMIN_EMAIL=gv@truong.vn \
  -e ADMIN_PASSWORD=MatKhauManhCuaBan \
  -e TEACHER_INVITE_CODE=MA_MOI_GIAO_VIEN \
  linguaread

# 3. Cài Caddy làm reverse proxy HTTPS tự động (cài 1 lần)
echo "hoc.tenmien.vn { reverse_proxy 127.0.0.1:8000 }" | sudo tee /etc/caddy/Caddyfile
sudo systemctl reload caddy
```

---

## Bước 3: Biến môi trường bảo mật khuyên dùng khi công khai

Khi gửi link cho học sinh truy cập công khai trên Internet, nên đặt thêm các biến sau trong mục **Variables / Environment**:

| Biến môi trường | Ý nghĩa | Mặc định |
| --- | --- | --- |
| `STORAGE_DIR` | Thư mục lưu DB & file upload (gắn vào Volume `/data`) | Thư mục dự án |
| `TEACHER_INVITE_CODE` | Khi đặt mã này, ai chọn vai trò **Giáo viên** lúc đăng ký phải nhập đúng mã mời (học sinh đăng ký bình thường không cần mã) | Không bật |
| `SEED_DEMO` | Đặt `0` để **không** tạo tài khoản mẫu công khai `teacher123` / `student123` | `1` |
| `ADMIN_EMAIL` | Tự động tạo tài khoản Giáo viên thật khi khởi động lần đầu | *(trống)* |
| `ADMIN_PASSWORD` | Mật khẩu cho `ADMIN_EMAIL` (tối thiểu 6 ký tự) | *(trống)* |
| `ADMIN_NAME` | Tên hiển thị của tài khoản Giáo viên thật | `Giáo viên` |

---

## Kiểm tra sau khi deploy
- Mở `https://<ten-mien-cua-ban>/api/health` → thấy `{"status": "ok"}`.
- Đăng nhập tài khoản Giáo viên, thử tải lên 1 video `.mp4` hoặc file `.pdf` rồi mở bằng điện thoại qua 4G để kiểm tra phát và tua mượt.
