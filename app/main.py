import csv
import io
import os
import re
import uuid
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from urllib.parse import quote

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel
from starlette.middleware.sessions import SessionMiddleware

from . import db

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")
SECRET_KEY = os.environ.get("SECRET_KEY", "")
if not ADMIN_PASSWORD or not SECRET_KEY:
    raise RuntimeError("Thiếu ADMIN_PASSWORD hoặc SECRET_KEY trong file .env")

LABELS = {
    "con_han": "Còn hạn",
    "het_han": "Hết hạn",
    "huy": "Đã hủy",
    "cho_xu_ly": "Chờ xử lý",
    "dang_xu_ly": "Đang xử lý",
    "hoan_tat": "Hoàn tất",
    "cho_gui": "Chờ gửi hàng",
    "da_gui": "Đã gửi hàng",
    "da_nhan": "Đã nhận hàng",
    "dang_sua": "Đang sửa",
    "sua_xong": "Đã sửa xong",
    "da_gui_lai": "Đã gửi lại",
    "tu_choi": "Từ chối",
}

FLOW = [
    ("cho_gui", "Đã tạo phiếu, chờ gửi hàng"),
    ("da_gui", "Khách đã gửi hàng"),
    ("da_nhan", "Đã nhận hàng"),
    ("dang_sua", "Đang sửa"),
    ("sua_xong", "Đã sửa xong"),
    ("da_gui_lai", "Đã gửi lại"),
]

CARRIERS = {"Viettel Post", "GHN", "GHTK", "J&T", "Vietnam Post"}
TRACKING_RE = re.compile(r"^[A-Za-z0-9-]{4,40}$")
STORED_NAME = re.compile(r"^[a-f0-9]{32}\.(jpg|jpeg|png|webp|gif|mp4|webm|mov|m4v)$")

FIELD_LABELS = {
    "ten": "tên",
    "sdt": "số điện thoại",
    "san_pham": "sản phẩm",
    "serial": "serial",
    "ngay_mua": "ngày mua",
    "so_thang": "số tháng",
    "mo_ta": "mô tả lỗi",
    "dia_chi": "địa chỉ",
    "ma_hoac_serial": "mã phiếu hoặc serial",
    "trang_thai": "trạng thái",
    "ghi_chu": "ghi chú",
    "mat_khau": "mật khẩu",
}


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db.init_db()
    db.ensure_bootstrap_admin(ADMIN_PASSWORD)
    yield


app = FastAPI(title="Bảo hành", lifespan=lifespan, docs_url=None, redoc_url=None)
app.add_middleware(
    SessionMiddleware,
    secret_key=SECRET_KEY,
    session_cookie="bh_session",
    max_age=60 * 60 * 8,
    same_site="lax",
    https_only=False,
)
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")
templates = Jinja2Templates(directory=Path(__file__).parent / "templates")


@app.exception_handler(RequestValidationError)
async def validation_error(_request: Request, exc: RequestValidationError):
    labels: list[str] = []
    for err in exc.errors():
        key = next((str(item) for item in reversed(err.get("loc", [])) if str(item) != "body"), "")
        labels.append(FIELD_LABELS.get(key, "dữ liệu"))
    unique = list(dict.fromkeys(labels))
    return JSONResponse(
        status_code=400,
        content={"detail": "Kiểm tra lại: " + ", ".join(unique) + "."},
    )


class RegisterIn(BaseModel):
    ten: str
    sdt: str
    san_pham: str
    serial: str
    ngay_mua: date


class PhieuUpdate(BaseModel):
    ten: str
    sdt: str
    san_pham: str
    serial: str
    ngay_mua: date
    so_thang: int
    trang_thai: str
    ghi_chu: str = ""


class ClaimAction(BaseModel):
    hanh_dong: str
    trang_thai: str = ""
    van_don: str = ""
    ghi_chu: str = ""


class SanPhamIn(BaseModel):
    ma: str = ""
    ten: str
    mo_ta: str = ""
    so_thang: int = 12
    trang_thai: str = "active"


class NhanVienIn(BaseModel):
    ma: str = ""
    ten: str
    sdt: str = ""
    email: str = ""
    chuc_vu: str = ""
    vai_tro_id: int | None = None
    trang_thai: str = "active"
    tai_khoan: str = ""
    mat_khau: str = ""


class KhachHangIn(BaseModel):
    ma: str = ""
    ten: str
    sdt: str
    email: str = ""
    dia_chi: str = ""
    ghi_chu: str = ""


class VaiTroIn(BaseModel):
    ma: str = ""
    ten: str
    mo_ta: str = ""
    quyen: list[str] = []


class AddressParseIn(BaseModel):
    dia_chi: str
    che_do: str = "moi"


def session_user(request: Request) -> dict | None:
    raw = request.session.get("user")
    if not isinstance(raw, dict) or not raw.get("id"):
        return None
    return raw


def admin_logged_in(request: Request) -> bool:
    return session_user(request) is not None


def user_perms(request: Request) -> set[str]:
    user = session_user(request)
    if not user:
        return set()
    return set(user.get("quyen") or [])


def has_perm(request: Request, *perms: str) -> bool:
    current = user_perms(request)
    return any(item in current for item in perms)


def require_admin(request: Request) -> dict:
    user = session_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="Cần đăng nhập quản trị.")
    return user


def require_perm(request: Request, *perms: str) -> dict:
    user = require_admin(request)
    if not has_perm(request, *perms):
        raise HTTPException(status_code=403, detail="Bạn không có quyền thực hiện thao tác này.")
    return user


def default_home(perms: set[str]) -> str:
    if "yeu_cau_xem" in perms or "yeu_cau_sua" in perms:
        return "/admin/yeu-cau"
    if "phieu_xem" in perms or "phieu_sua" in perms:
        return "/admin/phieu"
    if has_any_settings(perms):
        return "/admin/cai-dat"
    return "/admin/yeu-cau"


def has_any_settings(perms: set[str]) -> bool:
    return bool(
        perms
        & {"san_pham_ql", "nhan_vien_ql", "khach_hang_ql", "phan_quyen_ql"}
    )


def admin_page_or_login(request: Request, *perms: str):
    if not admin_logged_in(request):
        return RedirectResponse("/admin", status_code=303)
    if perms and not has_perm(request, *perms):
        return RedirectResponse(default_home(user_perms(request)), status_code=303)
    return None


def render_admin(request: Request, template: str, **context):
    user = session_user(request)
    perms = set(user.get("quyen") or []) if user else set()
    return templates.TemplateResponse(
        request,
        template,
        {
            "user": user,
            "perms": perms,
            **context,
        },
    )


def clean_username(value: str) -> str:
    text = value.strip()
    if not re.fullmatch(r"[A-Za-z0-9._-]{3,40}", text):
        raise HTTPException(
            status_code=400,
            detail="Tài khoản chỉ dùng chữ, số, dấu chấm, gạch dưới, gạch ngang (3-40 ký tự).",
        )
    return text


def clean_password(value: str, *, required: bool) -> str:
    text = value.strip()
    if not text:
        if required:
            raise HTTPException(status_code=400, detail="Mật khẩu không được để trống.")
        return ""
    if not (6 <= len(text) <= 72):
        raise HTTPException(status_code=400, detail="Mật khẩu phải từ 6 đến 72 ký tự.")
    return text


def clean_text(value: str, label: str, min_len: int, max_len: int) -> str:
    text = " ".join(value.split())
    if not (min_len <= len(text) <= max_len):
        raise HTTPException(status_code=400, detail=f"{label} phải từ {min_len} đến {max_len} ký tự.")
    return text


def clean_serial(value: str) -> str:
    text = value.strip()
    if not text or len(text) > 80 or any(ord(ch) < 32 for ch in text):
        raise HTTPException(status_code=400, detail="Serial phải từ 1 đến 80 ký tự.")
    return text


def require_phone(value: str) -> str:
    phone = db.normalize_phone(value)
    if not phone:
        raise HTTPException(
            status_code=400,
            detail="Số điện thoại không hợp lệ. Nhập số Việt Nam, ví dụ 0901234567.",
        )
    return phone


def require_purchase_date(value: date) -> date:
    if value > date.today():
        raise HTTPException(status_code=400, detail="Ngày mua không được ở tương lai.")
    return value


def clean_note(value: str) -> str:
    text = value.strip()
    if len(text) > 500:
        raise HTTPException(status_code=400, detail="Ghi chú tối đa 500 ký tự.")
    return text


def clean_tracking(value: str, label: str) -> str:
    text = "".join(value.split())
    if not TRACKING_RE.fullmatch(text):
        raise HTTPException(
            status_code=400,
            detail=f"{label} gồm 4 đến 40 ký tự chữ, số hoặc gạch ngang.",
        )
    return text


def clean_carrier(don_vi: str, don_vi_khac: str) -> str:
    if don_vi == "Khác":
        return clean_text(don_vi_khac, "Đơn vị vận chuyển", 2, 80)
    if don_vi not in CARRIERS:
        raise HTTPException(status_code=400, detail="Hãy chọn đơn vị vận chuyển.")
    return don_vi


def viettel_link(code: str) -> str:
    return "https://viettelpost.com.vn/tra-cuu-buu-pham?code=" + quote(code, safe="")


def clean_description(value: str) -> str:
    text = value.strip()
    if not (5 <= len(text) <= 2000):
        raise HTTPException(status_code=400, detail="Mô tả lỗi phải từ 5 đến 2000 ký tự.")
    return text


def clean_address(value: str) -> str:
    text = " ".join(value.split())
    if not (5 <= len(text) <= 400):
        raise HTTPException(status_code=400, detail="Địa chỉ phải từ 5 đến 400 ký tự.")
    return text


UPLOAD_DIR = BASE_DIR / "data" / "uploads"
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_UPLOADS = 3


def sniff_image(data: bytes, filename: str) -> tuple[str, str]:
    mime, ext = sniff_media(data, filename)
    if not mime.startswith("image/"):
        raise HTTPException(
            status_code=400,
            detail="Ảnh kiện hàng chỉ nhận JPG, PNG, WEBP hoặc GIF.",
        )
    return mime, ext


def sniff_media(data: bytes, filename: str) -> tuple[str, str]:
    ext = Path(filename).suffix.lower()
    mime = ""
    if data.startswith(b"\xff\xd8\xff") and ext in {".jpg", ".jpeg"}:
        mime = "image/jpeg"
    elif data.startswith(b"\x89PNG\r\n\x1a\n") and ext == ".png":
        mime = "image/png"
    elif data.startswith((b"GIF87a", b"GIF89a")) and ext == ".gif":
        mime = "image/gif"
    elif len(data) >= 12 and data.startswith(b"RIFF") and data[8:12] == b"WEBP" and ext == ".webp":
        mime = "image/webp"
    elif len(data) > 12 and data[4:8] == b"ftyp" and ext in {".mp4", ".m4v"}:
        mime = "video/mp4"
    elif len(data) > 12 and data[4:8] == b"ftyp" and ext == ".mov":
        mime = "video/quicktime"
    elif data.startswith(b"\x1a\x45\xdf\xa3") and ext == ".webm":
        mime = "video/webm"
    if not mime:
        raise HTTPException(
            status_code=400,
            detail="Chỉ nhận ảnh (JPG, PNG, WEBP, GIF) hoặc video (MP4, WEBM, MOV).",
        )
    stored_ext = ".jpg" if ext == ".jpeg" else ext
    return mime, stored_ext


def fmt_vi(iso: str | None) -> str:
    if not iso:
        return ""
    year, month, day = iso[:10].split("-")
    return f"{day}/{month}/{year}"


def fmt_when(value: str | None) -> str:
    if not value:
        return ""
    day, _, time = value.partition("T")
    clock = f" {time[:5]}" if time else ""
    return f"{fmt_vi(day)}{clock}"


def public_claim(row: dict) -> dict:
    status = row["trang_thai"]
    return {
        "id": row["id"],
        "ma": db.claim_code(row["id"]),
        "mo_ta": row["mo_ta"],
        "trang_thai": status,
        "trang_thai_nhan": LABELS[status],
        "created_at": row["created_at"],
        "co_the_gui": status == "cho_gui",
    }


def public_phieu(row: dict, claims: list[dict]) -> dict:
    status = db.effective_status(row["trang_thai"], row["ngay_het_han"])
    return {
        "ma": row["ma"],
        "san_pham": row["san_pham"],
        "serial": row["serial"],
        "ngay_mua": row["ngay_mua"],
        "so_thang": row["so_thang"],
        "ngay_het_han": row["ngay_het_han"],
        "trang_thai": status,
        "trang_thai_nhan": LABELS[status],
        "so_ngay_con_lai": None if status == "huy" else db.days_left(row["ngay_het_han"]),
        "yeu_cau": [public_claim(item) for item in claims],
    }


def admin_phieu(row: dict) -> dict:
    status = db.effective_status(row["trang_thai"], row["ngay_het_han"])
    return {
        "id": row["id"],
        "ma": row["ma"],
        "ten": row["ten"],
        "sdt": row["sdt"],
        "san_pham": row["san_pham"],
        "serial": row["serial"],
        "ngay_mua": row["ngay_mua"],
        "so_thang": row["so_thang"],
        "ngay_het_han": row["ngay_het_han"],
        "trang_thai": row["trang_thai"],
        "trang_thai_hieu_luc": status,
        "trang_thai_nhan": LABELS[status],
        "so_ngay_con_lai": None if status == "huy" else db.days_left(row["ngay_het_han"]),
        "ghi_chu": row["ghi_chu"],
        "created_at": row["created_at"],
    }


def media_public(files: list[dict], nhom: str) -> list[dict]:
    items = []
    for file in files:
        if (file.get("nhom") or "loi") != nhom:
            continue
        items.append(
            {
                "ten_goc": file["ten_goc"],
                "loai": file["loai"],
                "url": "/tep/" + file["duong_dan"],
            }
        )
    return items


def public_track(row: dict) -> dict:
    status = row["trang_thai"]
    index = next((i for i, item in enumerate(FLOW) if item[0] == status), -1)
    code = (row.get("van_don_tra") or "").strip()
    return {
        "ma": db.claim_code(row["id"]),
        "ten": row.get("ten") or row.get("ten_phieu") or "",
        "san_pham": row.get("san_pham") or row.get("san_pham_phieu") or "",
        "mo_ta": row["mo_ta"],
        "trang_thai": status,
        "trang_thai_nhan": LABELS.get(status, status),
        "created_at": row["created_at"],
        "don_vi_gui": row.get("don_vi_gui") or "",
        "van_don_gui": row.get("van_don_gui") or "",
        "van_don_tra": code,
        "link_viettel": viettel_link(code) if code else "",
        "co_the_gui": status == "cho_gui",
        "buoc": [
            {"ma": step, "nhan": label, "xong": index >= position}
            for position, (step, label) in enumerate(FLOW)
        ]
        if status != "tu_choi"
        else [],
        "loi": media_public(row.get("tep") or [], "loi"),
        "kien_hang": media_public(row.get("tep") or [], "kien"),
    }


def admin_claim(row: dict) -> dict:
    data = dict(row)
    data["ma_yc"] = db.claim_code(row["id"])
    data["trang_thai_nhan"] = LABELS.get(row["trang_thai"], row["trang_thai"])
    code = (row.get("van_don_tra") or "").strip()
    data["link_viettel"] = viettel_link(code) if code else ""
    return data


def require_claim_id(ma: str) -> int:
    claim_id = db.parse_claim_code(ma)
    if not claim_id:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiếu yêu cầu.")
    return claim_id


@app.get("/")
def lookup_page(request: Request):
    return templates.TemplateResponse(request, "lookup.html", {"active": "lookup"})


@app.get("/dang-ky")
def register_page(request: Request):
    return templates.TemplateResponse(request, "register.html", {"active": "register"})


@app.get("/gui-yeu-cau")
def claim_page(request: Request):
    return templates.TemplateResponse(request, "claim.html", {"active": "claim"})


@app.get("/api/san-pham")
def public_products():
    items = db.list_san_pham(active_only=True)
    return {
        "san_pham": [
            {
                "id": item["id"],
                "ma": item["ma"],
                "ten": item["ten"],
                "so_thang": item["so_thang"],
            }
            for item in items
        ]
    }


@app.post("/api/dia-chi/parse")
def parse_customer_address(body: AddressParseIn):
    text = " ".join(body.dia_chi.split())
    if len(text) < 5:
        raise HTTPException(status_code=400, detail="Hãy nhập địa chỉ chi tiết hơn.")
    mode = "LEGACY" if body.che_do == "cu" else "FROM_2025"
    try:
        from vietnamadminunits import parse_address
        from vietnamadminunits.parser import ParseMode

        unit = parse_address(
            text,
            mode=ParseMode.LEGACY if mode == "LEGACY" else ParseMode.FROM_2025,
            keep_street=True,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=400,
            detail="Không suy ra được đơn vị hành chính từ địa chỉ này.",
        ) from exc
    if not getattr(unit, "province", None):
        raise HTTPException(status_code=400, detail="Không nhận diện được tỉnh / thành phố.")
    return {
        "che_do": "cu" if mode == "LEGACY" else "moi",
        "tinh": unit.province or "",
        "quan": getattr(unit, "district", None) or "",
        "xa": unit.ward or "",
        "chi_tiet": unit.street or "",
        "day_du": unit.get_address() if hasattr(unit, "get_address") else str(unit),
    }


@app.post("/api/register")
def register(body: RegisterIn):
    ten = clean_text(body.ten, "Tên", 2, 120)
    san_pham = clean_text(body.san_pham, "Sản phẩm", 2, 120)
    serial = clean_serial(body.serial)
    phone = require_phone(body.sdt)
    ngay_mua = require_purchase_date(body.ngay_mua)
    try:
        row = db.create_phieu(ten, phone, san_pham, serial, ngay_mua, db.DEFAULT_MONTHS)
    except db.DuplicateSerial:
        raise HTTPException(status_code=409, detail="Serial này đã được đăng ký bảo hành.") from None
    phieu = public_phieu(row, [])
    return {
        "message": f"Đã đăng ký phiếu {row['ma']}. Bảo hành đến {fmt_vi(row['ngay_het_han'])}.",
        "phieu": phieu,
    }


@app.get("/api/lookup")
def lookup(q: str = ""):
    q = q.strip()
    if not q:
        raise HTTPException(status_code=400, detail="Hãy nhập serial, số điện thoại hoặc mã phiếu.")
    if len(q) > 80:
        raise HTTPException(status_code=400, detail="Nội dung tra cứu quá dài.")
    items = [public_phieu(row, db.claims_for(row["id"])) for row in db.search(q)]
    return {"items": items}


@app.get("/api/theo-doi")
def track_lookup(q: str = ""):
    q = q.strip()
    if not q:
        raise HTTPException(
            status_code=400,
            detail="Hãy nhập mã phiếu yêu cầu, số điện thoại hoặc mã vận đơn.",
        )
    if len(q) > 80:
        raise HTTPException(status_code=400, detail="Nội dung tra cứu quá dài.")
    return {"items": [public_track(row) for row in db.find_claims(q)]}


@app.get("/xac-nhan-gui/{ma}")
def ship_page(ma: str, request: Request):
    claim_id = db.parse_claim_code(ma)
    row = db.get_claim(claim_id) if claim_id else None
    return templates.TemplateResponse(
        request,
        "ship.html",
        {"active": "claim", "claim": public_track(row) if row else None},
    )


@app.get("/api/yeu-cau/{ma}")
def claim_detail(ma: str):
    row = db.get_claim(require_claim_id(ma))
    if not row:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiếu yêu cầu.")
    return public_track(row)


@app.post("/api/yeu-cau/{ma}/gui-hang")
async def confirm_ship(
    ma: str,
    don_vi: str = Form(...),
    van_don: str = Form(...),
    don_vi_khac: str = Form(""),
    kien: list[UploadFile] = File(default=[]),
):
    claim_id = require_claim_id(ma)
    current = db.get_claim(claim_id)
    if not current:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiếu yêu cầu.")
    if current["trang_thai"] != "cho_gui":
        raise HTTPException(status_code=400, detail="Phiếu này đã được xác nhận gửi hàng.")
    carrier = clean_carrier(don_vi, don_vi_khac)
    tracking = clean_tracking(van_don, "Mã vận đơn")
    chosen = [item for item in kien if item.filename]
    if not (1 <= len(chosen) <= MAX_UPLOADS):
        raise HTTPException(status_code=400, detail="Hãy gửi từ 1 đến 3 ảnh kiện hàng.")
    saved: list[Path] = []
    metadata: list[dict] = []
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    try:
        for item in chosen:
            data = await item.read()
            if not data:
                raise HTTPException(status_code=400, detail="Ảnh kiện hàng bị rỗng.")
            if len(data) > MAX_UPLOAD_BYTES:
                raise HTTPException(status_code=400, detail="Mỗi ảnh tối đa 20 MB.")
            mime, ext = sniff_image(data, item.filename or "")
            stored = f"{uuid.uuid4().hex}{ext}"
            path = UPLOAD_DIR / stored
            path.write_bytes(data)
            saved.append(path)
            original = Path(item.filename or "kien").name
            metadata.append({"ten_goc": original[:120], "duong_dan": stored, "loai": mime, "nhom": "kien"})
        claim = db.confirm_shipment(claim_id, carrier, tracking, metadata)
    except HTTPException:
        for path in saved:
            path.unlink(missing_ok=True)
        raise
    except ValueError as exc:
        for path in saved:
            path.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except Exception:
        for path in saved:
            path.unlink(missing_ok=True)
        raise
    return {
        "message": f"Đã ghi nhận gửi hàng cho {db.claim_code(claim['id'])}.",
        "yeu_cau": public_track(claim),
    }


@app.post("/api/claims")
async def create_claim(
    ten: str = Form(...),
    sdt: str = Form(...),
    dia_chi: str = Form(...),
    san_pham: str = Form(...),
    mo_ta: str = Form(...),
    tep: list[UploadFile] = File(default=[]),
):
    ten_clean = clean_text(ten, "Tên", 2, 120)
    phone = require_phone(sdt)
    address = clean_address(dia_chi)
    product = clean_text(san_pham, "Sản phẩm", 2, 120)
    catalog = db.find_active_san_pham_by_ten(product)
    if not catalog:
        raise HTTPException(
            status_code=400,
            detail="Hãy chọn sản phẩm trong danh mục bảo hành.",
        )
    product = catalog["ten"]
    description = clean_description(mo_ta)
    chosen = [item for item in tep if item.filename]
    if len(chosen) > MAX_UPLOADS:
        raise HTTPException(status_code=400, detail="Chỉ gửi được tối đa 3 ảnh hoặc video.")
    saved: list[Path] = []
    metadata: list[dict] = []
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    try:
        for item in chosen:
            data = await item.read()
            if not data:
                raise HTTPException(status_code=400, detail="Tệp đính kèm bị rỗng.")
            if len(data) > MAX_UPLOAD_BYTES:
                raise HTTPException(status_code=400, detail="Mỗi ảnh hoặc video tối đa 20 MB.")
            mime, ext = sniff_media(data, item.filename or "")
            stored = f"{uuid.uuid4().hex}{ext}"
            path = UPLOAD_DIR / stored
            path.write_bytes(data)
            saved.append(path)
            original = Path(item.filename or "tep").name
            metadata.append({"ten_goc": original[:120], "duong_dan": stored, "loai": mime})
        claim = db.create_yeu_cau(
            ten=ten_clean,
            sdt=phone,
            dia_chi=address,
            san_pham=product,
            mo_ta=description,
            tep=metadata,
        )
    except Exception:
        for path in saved:
            path.unlink(missing_ok=True)
        raise
    return {
        "message": f"Đã tạo phiếu {db.claim_code(claim['id'])}. Hãy xác nhận khi đã gửi hàng.",
        "ma": db.claim_code(claim["id"]),
        "tiep": f"/xac-nhan-gui/{db.claim_code(claim['id'])}",
        "yeu_cau": public_track(claim),
    }


@app.get("/admin")
def admin_page(request: Request, loi: int = 0):
    if admin_logged_in(request):
        return RedirectResponse(default_home(user_perms(request)), status_code=303)
    return templates.TemplateResponse(
        request,
        "admin_login.html",
        {"login_error": loi == 1},
    )


@app.get("/admin/phieu")
def admin_phieu_page(request: Request):
    denied = admin_page_or_login(request, "phieu_xem", "phieu_sua")
    if denied:
        return denied
    return render_admin(request, "admin_phieu.html", active="phieu")


@app.get("/admin/yeu-cau")
def admin_claim_page(request: Request):
    denied = admin_page_or_login(request, "yeu_cau_xem", "yeu_cau_sua")
    if denied:
        return denied
    return render_admin(request, "admin_yeu_cau.html", active="yeu_cau")


@app.get("/admin/cai-dat")
def admin_settings_page(request: Request):
    denied = admin_page_or_login(
        request, "san_pham_ql", "nhan_vien_ql", "khach_hang_ql", "phan_quyen_ql"
    )
    if denied:
        return denied
    return render_admin(
        request,
        "admin_cai_dat.html",
        active="cai_dat",
        settings_active="tong_quan",
        counts=db.settings_counts(),
    )


@app.get("/admin/cai-dat/san-pham")
def admin_products_page(request: Request):
    denied = admin_page_or_login(request, "san_pham_ql")
    if denied:
        return denied
    return render_admin(
        request, "admin_san_pham.html", active="cai_dat", settings_active="san_pham"
    )


@app.get("/admin/cai-dat/nhan-vien")
def admin_staff_page(request: Request):
    denied = admin_page_or_login(request, "nhan_vien_ql")
    if denied:
        return denied
    return render_admin(
        request, "admin_nhan_vien.html", active="cai_dat", settings_active="nhan_vien"
    )


@app.get("/admin/cai-dat/khach-hang")
def admin_customers_page(request: Request):
    denied = admin_page_or_login(request, "khach_hang_ql")
    if denied:
        return denied
    return render_admin(
        request, "admin_khach_hang.html", active="cai_dat", settings_active="khach_hang"
    )


@app.get("/admin/cai-dat/phan-quyen")
def admin_roles_page(request: Request):
    denied = admin_page_or_login(request, "phan_quyen_ql")
    if denied:
        return denied
    return render_admin(
        request,
        "admin_phan_quyen.html",
        active="cai_dat",
        settings_active="phan_quyen",
        permissions=db.PERMISSIONS,
    )


@app.post("/admin/login")
def admin_login(
    request: Request,
    tai_khoan: str = Form(...),
    mat_khau: str = Form(...),
):
    user = db.authenticate_user(tai_khoan, mat_khau)
    if not user:
        return RedirectResponse("/admin?loi=1", status_code=303)
    request.session.clear()
    request.session["user"] = {
        "id": user["id"],
        "ma": user["ma"],
        "ten": user["ten"],
        "tai_khoan": user["tai_khoan"],
        "vai_tro_id": user.get("vai_tro_id"),
        "vai_tro_ten": user.get("vai_tro_ten") or "",
        "quyen": user.get("quyen") or [],
    }
    return RedirectResponse(default_home(set(user.get("quyen") or [])), status_code=303)


@app.post("/admin/logout")
def admin_logout(request: Request):
    request.session.clear()
    return RedirectResponse("/admin", status_code=303)


@app.get("/admin/api/phieu")
def admin_phieu_data(request: Request):
    require_perm(request, "phieu_xem", "phieu_sua")
    return {"phieu": [admin_phieu(row) for row in db.list_phieu()]}


@app.get("/admin/api/yeu-cau")
def admin_claim_data(request: Request):
    require_perm(request, "yeu_cau_xem", "yeu_cau_sua")
    return {"yeu_cau": [admin_claim(row) for row in db.list_yeu_cau()]}


def _status_active(value: str) -> str:
    if value not in {"active", "ngung"}:
        raise HTTPException(status_code=400, detail="Trạng thái không hợp lệ.")
    return value


def _optional_role_id(value: int | None) -> int | None:
    if value is None:
        return None
    if not db.get_vai_tro(value):
        raise HTTPException(status_code=400, detail="Vai trò không tồn tại.")
    return value


@app.get("/admin/api/san-pham")
def admin_products_data(request: Request):
    require_perm(request, "san_pham_ql")
    return {"san_pham": db.list_san_pham()}


@app.post("/admin/api/san-pham")
def create_product(body: SanPhamIn, request: Request):
    require_perm(request, "san_pham_ql")
    if not (1 <= body.so_thang <= 120):
        raise HTTPException(status_code=400, detail="Số tháng bảo hành phải từ 1 đến 120.")
    try:
        row = db.create_san_pham(
            ma=clean_text(body.ma, "Mã sản phẩm", 0, 40) if body.ma.strip() else "",
            ten=clean_text(body.ten, "Tên sản phẩm", 2, 120),
            mo_ta=clean_note(body.mo_ta),
            so_thang=body.so_thang,
            trang_thai=_status_active(body.trang_thai),
        )
    except db.DuplicateCode:
        raise HTTPException(status_code=409, detail="Mã sản phẩm đã tồn tại.") from None
    return {"message": f"Đã thêm sản phẩm {row['ma']}.", "san_pham": row}


@app.patch("/admin/api/san-pham/{item_id}")
def patch_product(item_id: int, body: SanPhamIn, request: Request):
    require_perm(request, "san_pham_ql")
    if not (1 <= body.so_thang <= 120):
        raise HTTPException(status_code=400, detail="Số tháng bảo hành phải từ 1 đến 120.")
    try:
        row = db.update_san_pham(
            item_id,
            ma=clean_text(body.ma, "Mã sản phẩm", 1, 40),
            ten=clean_text(body.ten, "Tên sản phẩm", 2, 120),
            mo_ta=clean_note(body.mo_ta),
            so_thang=body.so_thang,
            trang_thai=_status_active(body.trang_thai),
        )
    except db.NotFound:
        raise HTTPException(status_code=404, detail="Không tìm thấy sản phẩm.") from None
    except db.DuplicateCode:
        raise HTTPException(status_code=409, detail="Mã sản phẩm đã tồn tại.") from None
    return {"message": f"Đã cập nhật sản phẩm {row['ma']}.", "san_pham": row}


@app.delete("/admin/api/san-pham/{item_id}")
def delete_product(item_id: int, request: Request):
    require_perm(request, "san_pham_ql")
    try:
        db.delete_san_pham(item_id)
    except db.NotFound:
        raise HTTPException(status_code=404, detail="Không tìm thấy sản phẩm.") from None
    return {"message": "Đã xóa sản phẩm."}


@app.get("/admin/api/nhan-vien")
def admin_staff_data(request: Request):
    require_perm(request, "nhan_vien_ql")
    return {"nhan_vien": db.list_nhan_vien(), "vai_tro": db.list_vai_tro()}


@app.post("/admin/api/nhan-vien")
def create_staff(body: NhanVienIn, request: Request):
    require_perm(request, "nhan_vien_ql")
    phone = require_phone(body.sdt) if body.sdt.strip() else ""
    try:
        row = db.create_nhan_vien(
            ma=clean_text(body.ma, "Mã nhân viên", 0, 40) if body.ma.strip() else "",
            ten=clean_text(body.ten, "Tên nhân viên", 2, 120),
            sdt=phone,
            email=clean_text(body.email, "Email", 0, 120) if body.email.strip() else "",
            chuc_vu=clean_text(body.chuc_vu, "Chức vụ", 0, 80) if body.chuc_vu.strip() else "",
            vai_tro_id=_optional_role_id(body.vai_tro_id),
            trang_thai=_status_active(body.trang_thai),
            tai_khoan=clean_username(body.tai_khoan),
            mat_khau=clean_password(body.mat_khau, required=True),
        )
    except db.DuplicateCode:
        raise HTTPException(
            status_code=409,
            detail="Mã nhân viên hoặc tài khoản đăng nhập đã tồn tại.",
        ) from None
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return {"message": f"Đã thêm nhân viên {row['ma']}.", "nhan_vien": row}


@app.patch("/admin/api/nhan-vien/{item_id}")
def patch_staff(item_id: int, body: NhanVienIn, request: Request):
    user = require_perm(request, "nhan_vien_ql")
    phone = require_phone(body.sdt) if body.sdt.strip() else ""
    if item_id == user["id"] and body.trang_thai != "active":
        raise HTTPException(status_code=400, detail="Không thể ngưng tài khoản đang đăng nhập.")
    try:
        row = db.update_nhan_vien(
            item_id,
            ma=clean_text(body.ma, "Mã nhân viên", 1, 40),
            ten=clean_text(body.ten, "Tên nhân viên", 2, 120),
            sdt=phone,
            email=clean_text(body.email, "Email", 0, 120) if body.email.strip() else "",
            chuc_vu=clean_text(body.chuc_vu, "Chức vụ", 0, 80) if body.chuc_vu.strip() else "",
            vai_tro_id=_optional_role_id(body.vai_tro_id),
            trang_thai=_status_active(body.trang_thai),
            tai_khoan=clean_username(body.tai_khoan),
            mat_khau=clean_password(body.mat_khau, required=False),
        )
    except db.NotFound:
        raise HTTPException(status_code=404, detail="Không tìm thấy nhân viên.") from None
    except db.DuplicateCode:
        raise HTTPException(
            status_code=409,
            detail="Mã nhân viên hoặc tài khoản đăng nhập đã tồn tại.",
        ) from None
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    if item_id == user["id"]:
        request.session["user"] = {
            "id": row["id"],
            "ma": row["ma"],
            "ten": row["ten"],
            "tai_khoan": row["tai_khoan"],
            "vai_tro_id": row.get("vai_tro_id"),
            "vai_tro_ten": row.get("vai_tro_ten") or "",
            "quyen": db.permissions_for_role(row.get("vai_tro_id")),
        }
    return {"message": f"Đã cập nhật nhân viên {row['ma']}.", "nhan_vien": row}


@app.delete("/admin/api/nhan-vien/{item_id}")
def delete_staff(item_id: int, request: Request):
    user = require_perm(request, "nhan_vien_ql")
    if item_id == user["id"]:
        raise HTTPException(status_code=400, detail="Không thể xóa tài khoản đang đăng nhập.")
    try:
        db.delete_nhan_vien(item_id)
    except db.NotFound:
        raise HTTPException(status_code=404, detail="Không tìm thấy nhân viên.") from None
    return {"message": "Đã xóa nhân viên."}


@app.get("/admin/api/khach-hang")
def admin_customers_data(request: Request):
    require_perm(request, "khach_hang_ql")
    return {"khach_hang": db.list_khach_hang()}


@app.post("/admin/api/khach-hang")
def create_customer(body: KhachHangIn, request: Request):
    require_perm(request, "khach_hang_ql")
    try:
        row = db.create_khach_hang(
            ma=clean_text(body.ma, "Mã khách hàng", 0, 40) if body.ma.strip() else "",
            ten=clean_text(body.ten, "Tên khách hàng", 2, 120),
            sdt=require_phone(body.sdt),
            email=clean_text(body.email, "Email", 0, 120) if body.email.strip() else "",
            dia_chi=clean_address(body.dia_chi) if body.dia_chi.strip() else "",
            ghi_chu=clean_note(body.ghi_chu),
        )
    except db.DuplicateCode:
        raise HTTPException(status_code=409, detail="Mã khách hàng đã tồn tại.") from None
    return {"message": f"Đã thêm khách hàng {row['ma']}.", "khach_hang": row}


@app.patch("/admin/api/khach-hang/{item_id}")
def patch_customer(item_id: int, body: KhachHangIn, request: Request):
    require_perm(request, "khach_hang_ql")
    try:
        row = db.update_khach_hang(
            item_id,
            ma=clean_text(body.ma, "Mã khách hàng", 1, 40),
            ten=clean_text(body.ten, "Tên khách hàng", 2, 120),
            sdt=require_phone(body.sdt),
            email=clean_text(body.email, "Email", 0, 120) if body.email.strip() else "",
            dia_chi=clean_address(body.dia_chi) if body.dia_chi.strip() else "",
            ghi_chu=clean_note(body.ghi_chu),
        )
    except db.NotFound:
        raise HTTPException(status_code=404, detail="Không tìm thấy khách hàng.") from None
    except db.DuplicateCode:
        raise HTTPException(status_code=409, detail="Mã khách hàng đã tồn tại.") from None
    return {"message": f"Đã cập nhật khách hàng {row['ma']}.", "khach_hang": row}


@app.delete("/admin/api/khach-hang/{item_id}")
def delete_customer(item_id: int, request: Request):
    require_perm(request, "khach_hang_ql")
    try:
        db.delete_khach_hang(item_id)
    except db.NotFound:
        raise HTTPException(status_code=404, detail="Không tìm thấy khách hàng.") from None
    return {"message": "Đã xóa khách hàng."}


@app.get("/admin/api/vai-tro")
def admin_roles_data(request: Request):
    require_perm(request, "phan_quyen_ql")
    return {"vai_tro": db.list_vai_tro(), "quyen": [{"ma": k, "ten": v} for k, v in db.PERMISSIONS]}


@app.post("/admin/api/vai-tro")
def create_role(body: VaiTroIn, request: Request):
    require_perm(request, "phan_quyen_ql")
    try:
        row = db.create_vai_tro(
            ma=clean_text(body.ma, "Mã vai trò", 0, 40) if body.ma.strip() else "",
            ten=clean_text(body.ten, "Tên vai trò", 2, 80),
            mo_ta=clean_note(body.mo_ta),
            quyen=body.quyen,
        )
    except db.DuplicateCode:
        raise HTTPException(status_code=409, detail="Mã vai trò đã tồn tại.") from None
    return {"message": f"Đã thêm vai trò {row['ma']}.", "vai_tro": row}


@app.patch("/admin/api/vai-tro/{item_id}")
def patch_role(item_id: int, body: VaiTroIn, request: Request):
    require_perm(request, "phan_quyen_ql")
    try:
        row = db.update_vai_tro(
            item_id,
            ma=clean_text(body.ma, "Mã vai trò", 1, 40),
            ten=clean_text(body.ten, "Tên vai trò", 2, 80),
            mo_ta=clean_note(body.mo_ta),
            quyen=body.quyen,
        )
    except db.NotFound:
        raise HTTPException(status_code=404, detail="Không tìm thấy vai trò.") from None
    except db.DuplicateCode:
        raise HTTPException(status_code=409, detail="Mã vai trò đã tồn tại.") from None
    return {"message": f"Đã cập nhật vai trò {row['ma']}.", "vai_tro": row}


@app.delete("/admin/api/vai-tro/{item_id}")
def delete_role(item_id: int, request: Request):
    require_perm(request, "phan_quyen_ql")
    try:
        db.delete_vai_tro(item_id)
    except db.NotFound:
        raise HTTPException(status_code=404, detail="Không tìm thấy vai trò.") from None
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return {"message": "Đã xóa vai trò."}


@app.patch("/admin/api/phieu/{phieu_id}")
def patch_phieu(phieu_id: int, body: PhieuUpdate, request: Request):
    require_perm(request, "phieu_sua")
    if body.trang_thai not in {"con_han", "huy"}:
        raise HTTPException(status_code=400, detail="Trạng thái phiếu không hợp lệ.")
    if not (1 <= body.so_thang <= 120):
        raise HTTPException(status_code=400, detail="Số tháng bảo hành phải từ 1 đến 120.")
    try:
        row = db.update_phieu(
            phieu_id,
            ten=clean_text(body.ten, "Tên", 2, 120),
            sdt=require_phone(body.sdt),
            san_pham=clean_text(body.san_pham, "Sản phẩm", 2, 120),
            serial=clean_serial(body.serial),
            ngay_mua=require_purchase_date(body.ngay_mua),
            so_thang=body.so_thang,
            trang_thai=body.trang_thai,
            ghi_chu=clean_note(body.ghi_chu),
        )
    except db.NotFound:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiếu.") from None
    except db.DuplicateSerial:
        raise HTTPException(status_code=409, detail="Serial này đã thuộc phiếu khác.") from None
    return {"message": f"Đã cập nhật phiếu {row['ma']}.", "phieu": admin_phieu(row)}


@app.patch("/admin/api/yeu-cau/{yeu_cau_id}")
def patch_claim(yeu_cau_id: int, body: ClaimAction, request: Request):
    require_perm(request, "yeu_cau_sua")
    note = clean_note(body.ghi_chu)
    tracking = clean_tracking(body.van_don, "Mã vận đơn Viettel") if body.hanh_dong == "gui_lai" else ""
    try:
        row = db.apply_claim_action(
            yeu_cau_id,
            hanh_dong=body.hanh_dong,
            trang_thai=body.trang_thai,
            van_don=tracking,
            ghi_chu=note,
        )
    except db.NotFound:
        raise HTTPException(status_code=404, detail="Không tìm thấy yêu cầu.") from None
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return {"message": f"Đã cập nhật {db.claim_code(row['id'])}.", "yeu_cau": admin_claim(row)}


@app.get("/admin/export.csv")
def export_csv(request: Request):
    require_perm(request, "xuat_csv")
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "Mã phiếu",
            "Tên khách",
            "Số điện thoại",
            "Sản phẩm",
            "Serial",
            "Ngày mua",
            "Số tháng",
            "Ngày hết hạn",
            "Trạng thái phiếu",
            "Ghi chú phiếu",
            "Mã yêu cầu",
            "Tên người gửi",
            "Số điện thoại người gửi",
            "Địa chỉ",
            "Sản phẩm cần bảo hành",
            "Đơn vị vận chuyển",
            "Mã vận đơn gửi đi",
            "Mã vận đơn Viettel gửi lại",
            "Mô tả lỗi",
            "Tệp đính kèm",
            "Trạng thái yêu cầu",
            "Ghi chú yêu cầu",
            "Ngày gửi yêu cầu",
        ]
    )
    names = db.tep_names()

    def claim_cells(claim_id, ten, phone, address, product, carrier, outbound, inbound, description, status, note, when):
        return [
            db.claim_code(claim_id) if claim_id else "",
            ten or "",
            phone or "",
            address or "",
            product or "",
            carrier or "",
            outbound or "",
            inbound or "",
            description or "",
            names.get(claim_id, "") if claim_id else "",
            status,
            note or "",
            when,
        ]

    for row in db.export_rows():
        status = db.effective_status(row["trang_thai"], row["ngay_het_han"])
        claim_status = LABELS.get(row["yeu_cau_trang_thai"] or "", "")
        writer.writerow(
            [
                row["ma"],
                row["ten"],
                row["sdt"],
                row["san_pham"],
                row["serial"],
                fmt_vi(row["ngay_mua"]),
                row["so_thang"],
                fmt_vi(row["ngay_het_han"]),
                LABELS[status],
                row["ghi_chu"] or "",
                *claim_cells(
                    row["yeu_cau_id"],
                    row["ten_gui"],
                    row["sdt_gui"],
                    row["dia_chi"],
                    row["san_pham_gui"],
                    row["don_vi_gui"],
                    row["van_don_gui"],
                    row["van_don_tra"],
                    row["mo_ta"],
                    claim_status,
                    row["yeu_cau_ghi_chu"],
                    fmt_when(row["yeu_cau_luc"]),
                ),
            ]
        )
    for row in db.export_standalone_claims():
        writer.writerow(
            [
                "",
                row["ten"],
                row["sdt"],
                row["san_pham"],
                "",
                "",
                "",
                "",
                "",
                "",
                *claim_cells(
                    row["id"],
                    row["ten"],
                    row["sdt"],
                    row["dia_chi"],
                    row["san_pham"],
                    row["don_vi_gui"],
                    row["van_don_gui"],
                    row["van_don_tra"],
                    row["mo_ta"],
                    LABELS.get(row["trang_thai"], ""),
                    row["ghi_chu"],
                    fmt_when(row["created_at"]),
                ),
            ]
        )
    return Response(
        content=buffer.getvalue().encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="bao-hanh.csv"'},
    )


@app.get("/admin/tep/{tep_id}")
def admin_file(tep_id: int, request: Request):
    require_perm(request, "yeu_cau_xem", "yeu_cau_sua")
    row = db.get_tep(tep_id)
    if not row:
        raise HTTPException(status_code=404, detail="Không tìm thấy tệp.")
    path = (UPLOAD_DIR / row["duong_dan"]).resolve()
    if not path.is_relative_to(UPLOAD_DIR.resolve()) or not path.is_file():
        raise HTTPException(status_code=404, detail="Không tìm thấy tệp.")
    return FileResponse(path, media_type=row["loai"], filename=row["ten_goc"])


@app.get("/tep/{name}")
def public_file(name: str):
    if not STORED_NAME.fullmatch(name):
        raise HTTPException(status_code=404, detail="Không tìm thấy tệp.")
    row = db.tep_by_stored(name)
    path = (UPLOAD_DIR / name).resolve()
    if not row or not path.is_relative_to(UPLOAD_DIR.resolve()) or not path.is_file():
        raise HTTPException(status_code=404, detail="Không tìm thấy tệp.")
    return FileResponse(path, media_type=row["loai"])
