# Bảo hành

Ứng dụng bảo hành nội bộ: FastAPI + SQLite.

Trang khách dùng để đăng ký / tra cứu. Nhân viên đăng nhập tại `/admin`.

## Chạy local

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env
# sửa ADMIN_PASSWORD và SECRET_KEY trong .env
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8765
```

Mở http://127.0.0.1:8765 và http://127.0.0.1:8765/admin

Tài khoản khởi tạo lần đầu: `admin` với mật khẩu trong `ADMIN_PASSWORD`. Sau khi đã có nhân viên, đăng nhập bằng tài khoản nhân viên.

## Docker

```bash
cp .env.example .env
docker compose up -d --build
```

App lắng nghe `127.0.0.1:8765`. Dữ liệu nằm trong `./data` (không đưa vào git).

## CSS

```bash
npm install
npm run build:css
```
