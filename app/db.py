import calendar
import hashlib
import re
import secrets
import sqlite3
import uuid
from datetime import date, datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "warranty.db"
DEFAULT_MONTHS = 12


class NotFound(Exception):
    pass


class DuplicateSerial(Exception):
    pass


class DuplicateCode(Exception):
    pass


class Ambiguous(Exception):
    pass


def connect() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    conn = connect()
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS phieu (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ma TEXT NOT NULL UNIQUE COLLATE NOCASE,
                ten TEXT NOT NULL,
                sdt TEXT NOT NULL,
                san_pham TEXT NOT NULL,
                serial TEXT NOT NULL UNIQUE COLLATE NOCASE,
                ngay_mua TEXT NOT NULL,
                so_thang INTEGER NOT NULL,
                ngay_het_han TEXT NOT NULL,
                trang_thai TEXT NOT NULL,
                ghi_chu TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS yeu_cau (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                phieu_id INTEGER REFERENCES phieu(id),
                ten TEXT NOT NULL DEFAULT '',
                sdt TEXT NOT NULL DEFAULT '',
                dia_chi TEXT NOT NULL DEFAULT '',
                san_pham TEXT NOT NULL DEFAULT '',
                mo_ta TEXT NOT NULL,
                trang_thai TEXT NOT NULL,
                ghi_chu TEXT NOT NULL DEFAULT '',
                van_don_gui TEXT NOT NULL DEFAULT '',
                don_vi_gui TEXT NOT NULL DEFAULT '',
                van_don_tra TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS yeu_cau_tep (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                yeu_cau_id INTEGER NOT NULL REFERENCES yeu_cau(id),
                ten_goc TEXT NOT NULL,
                duong_dan TEXT NOT NULL,
                loai TEXT NOT NULL,
                nhom TEXT NOT NULL DEFAULT 'loi'
            );

            CREATE INDEX IF NOT EXISTS idx_phieu_sdt ON phieu(sdt);
            CREATE INDEX IF NOT EXISTS idx_yeu_cau_phieu ON yeu_cau(phieu_id);
            CREATE INDEX IF NOT EXISTS idx_tep_yeu_cau ON yeu_cau_tep(yeu_cau_id);
            """
        )
        _migrate_yeu_cau(conn)
        _ensure_settings_tables(conn)
        conn.commit()
    finally:
        conn.close()


PERMISSIONS = [
    ("yeu_cau_xem", "Xem yêu cầu bảo hành"),
    ("yeu_cau_sua", "Sửa yêu cầu bảo hành"),
    ("phieu_xem", "Xem phiếu bảo hành"),
    ("phieu_sua", "Sửa phiếu bảo hành"),
    ("san_pham_ql", "Quản lý sản phẩm"),
    ("nhan_vien_ql", "Quản lý nhân viên"),
    ("khach_hang_ql", "Quản lý khách hàng"),
    ("phan_quyen_ql", "Quản lý phân quyền"),
    ("xuat_csv", "Xuất CSV"),
]

DEFAULT_ROLES = [
    (
        "quan_tri",
        "Quản trị",
        "Toàn quyền hệ thống",
        [key for key, _ in PERMISSIONS],
    ),
    (
        "nhan_vien",
        "Nhân viên",
        "Xử lý yêu cầu và phiếu bảo hành",
        ["yeu_cau_xem", "yeu_cau_sua", "phieu_xem", "phieu_sua", "xuat_csv"],
    ),
    (
        "chi_xem",
        "Chỉ xem",
        "Chỉ xem dữ liệu, không chỉnh sửa",
        ["yeu_cau_xem", "phieu_xem"],
    ),
]


def _ensure_settings_tables(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS san_pham (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ma TEXT NOT NULL UNIQUE COLLATE NOCASE,
            ten TEXT NOT NULL,
            mo_ta TEXT NOT NULL DEFAULT '',
            so_thang INTEGER NOT NULL DEFAULT 12,
            trang_thai TEXT NOT NULL DEFAULT 'active',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS vai_tro (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ma TEXT NOT NULL UNIQUE COLLATE NOCASE,
            ten TEXT NOT NULL,
            mo_ta TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS vai_tro_quyen (
            vai_tro_id INTEGER NOT NULL REFERENCES vai_tro(id) ON DELETE CASCADE,
            quyen TEXT NOT NULL,
            PRIMARY KEY (vai_tro_id, quyen)
        );

        CREATE TABLE IF NOT EXISTS nhan_vien (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ma TEXT NOT NULL UNIQUE COLLATE NOCASE,
            ten TEXT NOT NULL,
            sdt TEXT NOT NULL DEFAULT '',
            email TEXT NOT NULL DEFAULT '',
            chuc_vu TEXT NOT NULL DEFAULT '',
            vai_tro_id INTEGER REFERENCES vai_tro(id),
            tai_khoan TEXT NOT NULL DEFAULT '' COLLATE NOCASE,
            mat_khau_hash TEXT NOT NULL DEFAULT '',
            trang_thai TEXT NOT NULL DEFAULT 'active',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS khach_hang (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ma TEXT NOT NULL UNIQUE COLLATE NOCASE,
            ten TEXT NOT NULL,
            sdt TEXT NOT NULL,
            email TEXT NOT NULL DEFAULT '',
            dia_chi TEXT NOT NULL DEFAULT '',
            ghi_chu TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_san_pham_ten ON san_pham(ten);
        CREATE INDEX IF NOT EXISTS idx_nhan_vien_ten ON nhan_vien(ten);
        CREATE INDEX IF NOT EXISTS idx_khach_hang_sdt ON khach_hang(sdt);
        """
    )
    _migrate_nhan_vien_auth(conn)
    _seed_roles(conn)


def _migrate_nhan_vien_auth(conn: sqlite3.Connection) -> None:
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(nhan_vien)")}
    if "tai_khoan" not in columns:
        conn.execute("ALTER TABLE nhan_vien ADD COLUMN tai_khoan TEXT NOT NULL DEFAULT ''")
    if "mat_khau_hash" not in columns:
        conn.execute("ALTER TABLE nhan_vien ADD COLUMN mat_khau_hash TEXT NOT NULL DEFAULT ''")
    conn.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS idx_nhan_vien_tai_khoan
        ON nhan_vien(tai_khoan COLLATE NOCASE)
        WHERE tai_khoan != ''
        """
    )


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    rounds = 120000
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        rounds,
    ).hex()
    return f"pbkdf2_sha256${rounds}${salt}${digest}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, rounds_s, salt, digest = stored.split("$", 3)
    except ValueError:
        return False
    if algo != "pbkdf2_sha256":
        return False
    try:
        rounds = int(rounds_s)
    except ValueError:
        return False
    check = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        rounds,
    ).hex()
    return secrets.compare_digest(check, digest)


def public_nhan_vien(row: dict | None) -> dict | None:
    if not row:
        return None
    data = dict(row)
    data.pop("mat_khau_hash", None)
    data["co_mat_khau"] = bool(row.get("mat_khau_hash"))
    return data


def permissions_for_role(vai_tro_id: int | None) -> list[str]:
    if not vai_tro_id:
        return []
    conn = connect()
    try:
        rows = conn.execute(
            "SELECT quyen FROM vai_tro_quyen WHERE vai_tro_id = ? ORDER BY quyen",
            (vai_tro_id,),
        ).fetchall()
        return [row["quyen"] for row in rows]
    finally:
        conn.close()


def authenticate_user(tai_khoan: str, mat_khau: str) -> dict | None:
    account = tai_khoan.strip()
    if not account or not mat_khau:
        return None
    conn = connect()
    try:
        row = conn.execute(
            """
            SELECT n.*, v.ten AS vai_tro_ten, v.ma AS vai_tro_ma
            FROM nhan_vien n
            LEFT JOIN vai_tro v ON v.id = n.vai_tro_id
            WHERE n.tai_khoan = ? COLLATE NOCASE
            """,
            (account,),
        ).fetchone()
    finally:
        conn.close()
    if not row:
        return None
    user = dict(row)
    if user.get("trang_thai") != "active":
        return None
    if not user.get("mat_khau_hash") or not verify_password(mat_khau, user["mat_khau_hash"]):
        return None
    user["quyen"] = permissions_for_role(user.get("vai_tro_id"))
    return public_nhan_vien(user) | {"quyen": user["quyen"]}


def ensure_bootstrap_admin(password: str, username: str = "admin") -> None:
    if not password:
        return
    conn = connect()
    try:
        exists = conn.execute(
            "SELECT COUNT(*) AS c FROM nhan_vien WHERE tai_khoan != ''"
        ).fetchone()["c"]
        if exists:
            return
        role = conn.execute(
            "SELECT id FROM vai_tro WHERE ma = 'quan_tri' COLLATE NOCASE"
        ).fetchone()
        if not role:
            return
        now = _now()
        code = _next_code(conn, "nhan_vien", "NV")
        conn.execute(
            """
            INSERT INTO nhan_vien (
                ma, ten, sdt, email, chuc_vu, vai_tro_id, tai_khoan, mat_khau_hash,
                trang_thai, created_at, updated_at
            ) VALUES (?, ?, '', '', 'Quản trị hệ thống', ?, ?, ?, 'active', ?, ?)
            """,
            (
                code,
                "Quản trị viên",
                role["id"],
                username,
                hash_password(password),
                now,
                now,
            ),
        )
        conn.commit()
    except sqlite3.IntegrityError:
        conn.rollback()
    finally:
        conn.close()


def _seed_roles(conn: sqlite3.Connection) -> None:
    count = conn.execute("SELECT COUNT(*) AS c FROM vai_tro").fetchone()["c"]
    if count:
        return
    now = _now()
    for ma, ten, mo_ta, quyens in DEFAULT_ROLES:
        cur = conn.execute(
            """
            INSERT INTO vai_tro (ma, ten, mo_ta, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (ma, ten, mo_ta, now, now),
        )
        role_id = cur.lastrowid
        conn.executemany(
            "INSERT INTO vai_tro_quyen (vai_tro_id, quyen) VALUES (?, ?)",
            [(role_id, quyen) for quyen in quyens],
        )


def _migrate_yeu_cau(conn: sqlite3.Connection) -> None:
    columns = {row["name"]: row for row in conn.execute("PRAGMA table_info(yeu_cau)")}
    needs_rebuild = "dia_chi" not in columns or columns["phieu_id"]["notnull"] == 1
    if needs_rebuild:
        conn.execute(
            """
            CREATE TABLE yeu_cau_new (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                phieu_id INTEGER REFERENCES phieu(id),
                ten TEXT NOT NULL DEFAULT '',
                sdt TEXT NOT NULL DEFAULT '',
                dia_chi TEXT NOT NULL DEFAULT '',
                san_pham TEXT NOT NULL DEFAULT '',
                mo_ta TEXT NOT NULL,
                trang_thai TEXT NOT NULL,
                ghi_chu TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        ten = "ten" if "ten" in columns else "''"
        sdt = "sdt" if "sdt" in columns else "''"
        dia_chi = "dia_chi" if "dia_chi" in columns else "''"
        san_pham = "san_pham" if "san_pham" in columns else "''"
        conn.execute(
            f"""
            INSERT INTO yeu_cau_new (
                id, phieu_id, ten, sdt, dia_chi, san_pham, mo_ta, trang_thai,
                ghi_chu, created_at, updated_at
            )
            SELECT id, phieu_id, {ten}, {sdt}, {dia_chi}, {san_pham}, mo_ta,
                   trang_thai, ghi_chu, created_at, updated_at
            FROM yeu_cau
            """
        )
        conn.execute("DROP TABLE IF EXISTS yeu_cau_tep")
        conn.execute("DROP TABLE yeu_cau")
        conn.execute("ALTER TABLE yeu_cau_new RENAME TO yeu_cau")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_yeu_cau_phieu ON yeu_cau(phieu_id)")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS yeu_cau_tep (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            yeu_cau_id INTEGER NOT NULL REFERENCES yeu_cau(id),
            ten_goc TEXT NOT NULL,
            duong_dan TEXT NOT NULL,
            loai TEXT NOT NULL
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_tep_yeu_cau ON yeu_cau_tep(yeu_cau_id)")
    _ensure_claim_shipping(conn)


def _ensure_claim_shipping(conn: sqlite3.Connection) -> None:
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(yeu_cau)")}
    for name, definition in (
        ("van_don_gui", "TEXT NOT NULL DEFAULT ''"),
        ("don_vi_gui", "TEXT NOT NULL DEFAULT ''"),
        ("van_don_tra", "TEXT NOT NULL DEFAULT ''"),
    ):
        if name not in columns:
            conn.execute(f"ALTER TABLE yeu_cau ADD COLUMN {name} {definition}")
    tep_columns = {row["name"] for row in conn.execute("PRAGMA table_info(yeu_cau_tep)")}
    if "nhom" not in tep_columns:
        conn.execute("ALTER TABLE yeu_cau_tep ADD COLUMN nhom TEXT NOT NULL DEFAULT 'loi'")
    conn.execute("UPDATE yeu_cau SET trang_thai = 'cho_gui' WHERE trang_thai = 'cho_xu_ly'")
    conn.execute("UPDATE yeu_cau SET trang_thai = 'dang_sua' WHERE trang_thai = 'dang_xu_ly'")
    conn.execute("UPDATE yeu_cau SET trang_thai = 'sua_xong' WHERE trang_thai = 'hoan_tat'")


def add_months(value: date, months: int) -> date:
    month_index = value.month - 1 + months
    year = value.year + month_index // 12
    month = month_index % 12 + 1
    day = min(value.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def normalize_phone(value: str) -> str | None:
    if re.search(r"[A-Za-z]", value):
        return None
    digits = re.sub(r"\D", "", value)
    if digits.startswith("84"):
        digits = "0" + digits[2:]
    if re.fullmatch(r"0\d{8,10}", digits):
        return digits
    return None


def effective_status(trang_thai: str, ngay_het_han: str, today: date | None = None) -> str:
    if trang_thai == "huy":
        return "huy"
    today = today or date.today()
    if today > date.fromisoformat(ngay_het_han):
        return "het_han"
    return "con_han"


def days_left(ngay_het_han: str, today: date | None = None) -> int:
    today = today or date.today()
    return (date.fromisoformat(ngay_het_han) - today).days


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def create_phieu(
    ten: str,
    sdt: str,
    san_pham: str,
    serial: str,
    ngay_mua: date,
    so_thang: int = DEFAULT_MONTHS,
) -> dict:
    conn = connect()
    try:
        expiry = add_months(ngay_mua, so_thang).isoformat()
        cur = conn.execute(
            """
            INSERT INTO phieu (
                ma, ten, sdt, san_pham, serial, ngay_mua, so_thang,
                ngay_het_han, trang_thai, ghi_chu, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'con_han', '', ?)
            """,
            (
                f"TMP-{uuid.uuid4().hex}",
                ten,
                sdt,
                san_pham,
                serial,
                ngay_mua.isoformat(),
                so_thang,
                expiry,
                _now(),
            ),
        )
        new_id = cur.lastrowid
        ma = f"BH-{new_id:04d}"
        conn.execute("UPDATE phieu SET ma = ? WHERE id = ?", (ma, new_id))
        conn.commit()
        row = conn.execute("SELECT * FROM phieu WHERE id = ?", (new_id,)).fetchone()
        return dict(row)
    except sqlite3.IntegrityError as exc:
        conn.rollback()
        raise DuplicateSerial from exc
    finally:
        conn.close()


def search(q: str) -> list[dict]:
    q = q.strip()
    if not q:
        return []
    phone = normalize_phone(q)
    conn = connect()
    try:
        rows = conn.execute(
            """
            SELECT * FROM phieu
            WHERE ma = ? COLLATE NOCASE
               OR serial = ? COLLATE NOCASE
               OR (? IS NOT NULL AND sdt = ?)
            ORDER BY id DESC
            """,
            (q, q, phone, phone),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def get_phieu(phieu_id: int) -> dict | None:
    conn = connect()
    try:
        row = conn.execute("SELECT * FROM phieu WHERE id = ?", (phieu_id,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def find_by_key(key: str) -> dict:
    key = key.strip()
    if not key:
        raise NotFound
    conn = connect()
    try:
        by_ma = conn.execute(
            "SELECT * FROM phieu WHERE ma = ? COLLATE NOCASE", (key,)
        ).fetchall()
        by_serial = conn.execute(
            "SELECT * FROM phieu WHERE serial = ? COLLATE NOCASE", (key,)
        ).fetchall()
    finally:
        conn.close()
    if len(by_ma) == 1:
        return dict(by_ma[0])
    if len(by_serial) == 1:
        return dict(by_serial[0])
    if by_ma or by_serial:
        raise Ambiguous
    raise NotFound


def claims_for(phieu_id: int) -> list[dict]:
    conn = connect()
    try:
        rows = conn.execute(
            "SELECT * FROM yeu_cau WHERE phieu_id = ? ORDER BY id DESC",
            (phieu_id,),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def list_phieu() -> list[dict]:
    conn = connect()
    try:
        rows = conn.execute("SELECT * FROM phieu ORDER BY id DESC").fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def update_phieu(
    phieu_id: int,
    *,
    ten: str,
    sdt: str,
    san_pham: str,
    serial: str,
    ngay_mua: date,
    so_thang: int,
    trang_thai: str,
    ghi_chu: str,
) -> dict:
    if trang_thai not in {"con_han", "huy"}:
        raise ValueError(trang_thai)
    conn = connect()
    try:
        found = conn.execute("SELECT id FROM phieu WHERE id = ?", (phieu_id,)).fetchone()
        if not found:
            raise NotFound
        taken = conn.execute(
            "SELECT id FROM phieu WHERE serial = ? COLLATE NOCASE AND id != ?",
            (serial, phieu_id),
        ).fetchone()
        if taken:
            raise DuplicateSerial
        expiry = add_months(ngay_mua, so_thang).isoformat()
        conn.execute(
            """
            UPDATE phieu
            SET ten = ?, sdt = ?, san_pham = ?, serial = ?, ngay_mua = ?,
                so_thang = ?, ngay_het_han = ?, trang_thai = ?, ghi_chu = ?
            WHERE id = ?
            """,
            (
                ten,
                sdt,
                san_pham,
                serial,
                ngay_mua.isoformat(),
                so_thang,
                expiry,
                trang_thai,
                ghi_chu,
                phieu_id,
            ),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM phieu WHERE id = ?", (phieu_id,)).fetchone()
        return dict(row)
    except sqlite3.IntegrityError as exc:
        conn.rollback()
        raise DuplicateSerial from exc
    finally:
        conn.close()


_CLAIM_SQL = """
    SELECT y.id, y.phieu_id, y.ten, y.sdt, y.dia_chi, y.san_pham, y.mo_ta,
           y.trang_thai, y.ghi_chu, y.van_don_gui, y.don_vi_gui, y.van_don_tra,
           y.created_at, y.updated_at,
           p.ma, p.serial, p.ten AS ten_phieu, p.san_pham AS san_pham_phieu
    FROM yeu_cau y
    LEFT JOIN phieu p ON p.id = y.phieu_id
"""


def claim_code(claim_id: int) -> str:
    return f"YC-{claim_id:04d}"


def parse_claim_code(value: str) -> int | None:
    match = re.fullmatch(r"YC-(\d+)", value.strip(), re.IGNORECASE)
    if not match:
        return None
    return int(match.group(1))


def _attach_teps(conn: sqlite3.Connection, rows: list[dict]) -> list[dict]:
    if not rows:
        return []
    ids = [row["id"] for row in rows]
    placeholders = ",".join("?" for _ in ids)
    files = conn.execute(
        f"""
        SELECT id, yeu_cau_id, ten_goc, duong_dan, loai, nhom
        FROM yeu_cau_tep
        WHERE yeu_cau_id IN ({placeholders})
        ORDER BY id
        """,
        ids,
    ).fetchall()
    grouped: dict[int, list[dict]] = {}
    for item in files:
        data = dict(item)
        grouped.setdefault(data["yeu_cau_id"], []).append(data)
    for row in rows:
        row["tep"] = grouped.get(row["id"], [])
    return rows


def create_yeu_cau(
    *,
    ten: str,
    sdt: str,
    dia_chi: str,
    san_pham: str,
    mo_ta: str,
    tep: list[dict],
) -> dict:
    conn = connect()
    try:
        now = _now()
        cur = conn.execute(
            """
            INSERT INTO yeu_cau (
                phieu_id, ten, sdt, dia_chi, san_pham, mo_ta, trang_thai,
                ghi_chu, created_at, updated_at
            ) VALUES (NULL, ?, ?, ?, ?, ?, 'cho_gui', '', ?, ?)
            """,
            (ten, sdt, dia_chi, san_pham, mo_ta, now, now),
        )
        yeu_cau_id = cur.lastrowid
        for item in tep:
            conn.execute(
                """
                INSERT INTO yeu_cau_tep (yeu_cau_id, ten_goc, duong_dan, loai, nhom)
                VALUES (?, ?, ?, ?, ?)
                """,
                (yeu_cau_id, item["ten_goc"], item["duong_dan"], item["loai"], item.get("nhom") or "loi"),
            )
        conn.commit()
        row = conn.execute(_CLAIM_SQL + " WHERE y.id = ?", (yeu_cau_id,)).fetchone()
        return _attach_teps(conn, [dict(row)])[0]
    finally:
        conn.close()


def list_yeu_cau() -> list[dict]:
    conn = connect()
    try:
        rows = conn.execute(_CLAIM_SQL + " ORDER BY y.id DESC").fetchall()
        return _attach_teps(conn, [dict(row) for row in rows])
    finally:
        conn.close()


def _load_claim(conn: sqlite3.Connection, yeu_cau_id: int) -> dict:
    row = conn.execute(_CLAIM_SQL + " WHERE y.id = ?", (yeu_cau_id,)).fetchone()
    if not row:
        raise NotFound
    return _attach_teps(conn, [dict(row)])[0]


def get_claim(yeu_cau_id: int) -> dict | None:
    conn = connect()
    try:
        row = conn.execute(_CLAIM_SQL + " WHERE y.id = ?", (yeu_cau_id,)).fetchone()
        if not row:
            return None
        return _attach_teps(conn, [dict(row)])[0]
    finally:
        conn.close()


def find_claims(q: str) -> list[dict]:
    q = q.strip()
    if not q:
        return []
    phone = normalize_phone(q)
    claim_id = parse_claim_code(q)
    conn = connect()
    try:
        rows = conn.execute(
            _CLAIM_SQL
            + """
            WHERE (? IS NOT NULL AND y.id = ?)
               OR (? IS NOT NULL AND y.sdt = ?)
               OR y.van_don_gui = ? COLLATE NOCASE
               OR y.van_don_tra = ? COLLATE NOCASE
            ORDER BY y.id DESC
            """,
            (claim_id, claim_id, phone, phone, q, q),
        ).fetchall()
        return _attach_teps(conn, [dict(row) for row in rows])
    finally:
        conn.close()


def confirm_shipment(yeu_cau_id: int, don_vi: str, van_don: str, tep: list[dict]) -> dict:
    conn = connect()
    try:
        current = _load_claim(conn, yeu_cau_id)
        if current["trang_thai"] != "cho_gui":
            raise ValueError("Phiếu này đã được xác nhận gửi hàng.")
        conn.execute(
            """
            UPDATE yeu_cau
            SET don_vi_gui = ?, van_don_gui = ?, trang_thai = 'da_gui', updated_at = ?
            WHERE id = ?
            """,
            (don_vi, van_don, _now(), yeu_cau_id),
        )
        for item in tep:
            conn.execute(
                """
                INSERT INTO yeu_cau_tep (yeu_cau_id, ten_goc, duong_dan, loai, nhom)
                VALUES (?, ?, ?, ?, 'kien')
                """,
                (yeu_cau_id, item["ten_goc"], item["duong_dan"], item["loai"]),
            )
        conn.commit()
        return _load_claim(conn, yeu_cau_id)
    finally:
        conn.close()


def apply_claim_action(
    yeu_cau_id: int,
    *,
    hanh_dong: str,
    trang_thai: str = "",
    van_don: str = "",
    ghi_chu: str = "",
) -> dict:
    conn = connect()
    try:
        current = _load_claim(conn, yeu_cau_id)
        status = current["trang_thai"]
        fields = {"updated_at": _now()}
        if hanh_dong == "ghi_chu":
            fields["ghi_chu"] = ghi_chu
        elif hanh_dong == "nhan":
            if status not in {"cho_gui", "da_gui"}:
                raise ValueError("Chỉ xác nhận nhận hàng khi phiếu đang chờ hoặc đã được khách gửi.")
            fields["trang_thai"] = "da_nhan"
            fields["ghi_chu"] = ghi_chu
        elif hanh_dong == "sua":
            if status not in {"da_nhan", "dang_sua", "sua_xong"}:
                raise ValueError("Hãy xác nhận đã nhận hàng trước khi cập nhật sửa chữa.")
            if trang_thai not in {"dang_sua", "sua_xong"}:
                raise ValueError("Tình trạng sửa không hợp lệ.")
            fields["trang_thai"] = trang_thai
            fields["ghi_chu"] = ghi_chu
        elif hanh_dong == "gui_lai":
            if status != "sua_xong":
                raise ValueError("Chỉ gửi lại sau khi đã sửa xong.")
            if not van_don:
                raise ValueError("Hãy nhập mã vận đơn Viettel.")
            fields["trang_thai"] = "da_gui_lai"
            fields["van_don_tra"] = van_don
            fields["ghi_chu"] = ghi_chu
        elif hanh_dong == "tu_choi":
            if status == "da_gui_lai":
                raise ValueError("Phiếu đã gửi lại, không từ chối được.")
            fields["trang_thai"] = "tu_choi"
            fields["ghi_chu"] = ghi_chu
        else:
            raise ValueError("Thao tác không hợp lệ.")
        assignments = ", ".join(f"{key} = ?" for key in fields)
        conn.execute(
            f"UPDATE yeu_cau SET {assignments} WHERE id = ?",
            (*fields.values(), yeu_cau_id),
        )
        conn.commit()
        return _load_claim(conn, yeu_cau_id)
    finally:
        conn.close()


def get_tep(tep_id: int) -> dict | None:
    conn = connect()
    try:
        row = conn.execute(
            "SELECT id, yeu_cau_id, ten_goc, duong_dan, loai FROM yeu_cau_tep WHERE id = ?",
            (tep_id,),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def tep_by_stored(name: str) -> dict | None:
    conn = connect()
    try:
        row = conn.execute(
            "SELECT id, duong_dan, loai FROM yeu_cau_tep WHERE duong_dan = ?",
            (name,),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def export_rows() -> list[dict]:
    conn = connect()
    try:
        rows = conn.execute(
            """
            SELECT p.ma, p.ten, p.sdt, p.san_pham, p.serial, p.ngay_mua, p.so_thang,
                   p.ngay_het_han, p.trang_thai, p.ghi_chu,
                   y.id AS yeu_cau_id, y.ten AS ten_gui, y.sdt AS sdt_gui,
                   y.dia_chi, y.san_pham AS san_pham_gui, y.mo_ta,
                   y.don_vi_gui, y.van_don_gui, y.van_don_tra,
                   y.trang_thai AS yeu_cau_trang_thai,
                   y.ghi_chu AS yeu_cau_ghi_chu, y.created_at AS yeu_cau_luc
            FROM phieu p
            LEFT JOIN yeu_cau y ON y.phieu_id = p.id
            ORDER BY p.id, y.id
            """
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def export_standalone_claims() -> list[dict]:
    conn = connect()
    try:
        rows = conn.execute(
            """
            SELECT id, ten, sdt, dia_chi, san_pham, mo_ta, don_vi_gui, van_don_gui,
                   van_don_tra, trang_thai, ghi_chu, created_at
            FROM yeu_cau
            WHERE phieu_id IS NULL
            ORDER BY id
            """
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def tep_names() -> dict[int, str]:
    conn = connect()
    try:
        grouped: dict[int, list[str]] = {}
        for row in conn.execute("SELECT yeu_cau_id, ten_goc FROM yeu_cau_tep ORDER BY id"):
            grouped.setdefault(row["yeu_cau_id"], []).append(row["ten_goc"])
        return {key: "; ".join(names) for key, names in grouped.items()}
    finally:
        conn.close()


def _next_code(conn: sqlite3.Connection, table: str, prefix: str) -> str:
    row = conn.execute(f"SELECT COALESCE(MAX(id), 0) + 1 AS n FROM {table}").fetchone()
    return f"{prefix}-{int(row['n']):04d}"


def list_san_pham(active_only: bool = False) -> list[dict]:
    conn = connect()
    try:
        if active_only:
            rows = conn.execute(
                """
                SELECT * FROM san_pham
                WHERE trang_thai = 'active'
                ORDER BY ten COLLATE NOCASE
                """
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM san_pham ORDER BY trang_thai ASC, ten COLLATE NOCASE"
            ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def find_active_san_pham_by_ten(ten: str) -> dict | None:
    conn = connect()
    try:
        row = conn.execute(
            """
            SELECT * FROM san_pham
            WHERE trang_thai = 'active' AND ten = ? COLLATE NOCASE
            """,
            (ten.strip(),),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def get_san_pham(item_id: int) -> dict | None:
    conn = connect()
    try:
        row = conn.execute("SELECT * FROM san_pham WHERE id = ?", (item_id,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def create_san_pham(
    ma: str,
    ten: str,
    mo_ta: str = "",
    so_thang: int = DEFAULT_MONTHS,
    trang_thai: str = "active",
) -> dict:
    conn = connect()
    try:
        now = _now()
        code = ma or _next_code(conn, "san_pham", "SP")
        cur = conn.execute(
            """
            INSERT INTO san_pham (ma, ten, mo_ta, so_thang, trang_thai, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (code, ten, mo_ta, so_thang, trang_thai, now, now),
        )
        conn.commit()
        return dict(conn.execute("SELECT * FROM san_pham WHERE id = ?", (cur.lastrowid,)).fetchone())
    except sqlite3.IntegrityError as exc:
        conn.rollback()
        raise DuplicateCode from exc
    finally:
        conn.close()


def update_san_pham(
    item_id: int,
    *,
    ma: str,
    ten: str,
    mo_ta: str,
    so_thang: int,
    trang_thai: str,
) -> dict:
    conn = connect()
    try:
        cur = conn.execute(
            """
            UPDATE san_pham
            SET ma = ?, ten = ?, mo_ta = ?, so_thang = ?, trang_thai = ?, updated_at = ?
            WHERE id = ?
            """,
            (ma, ten, mo_ta, so_thang, trang_thai, _now(), item_id),
        )
        if cur.rowcount == 0:
            raise NotFound
        conn.commit()
        return dict(conn.execute("SELECT * FROM san_pham WHERE id = ?", (item_id,)).fetchone())
    except sqlite3.IntegrityError as exc:
        conn.rollback()
        raise DuplicateCode from exc
    finally:
        conn.close()


def delete_san_pham(item_id: int) -> None:
    conn = connect()
    try:
        cur = conn.execute("DELETE FROM san_pham WHERE id = ?", (item_id,))
        if cur.rowcount == 0:
            raise NotFound
        conn.commit()
    finally:
        conn.close()


def list_nhan_vien() -> list[dict]:
    conn = connect()
    try:
        rows = conn.execute(
            """
            SELECT n.*, v.ten AS vai_tro_ten, v.ma AS vai_tro_ma
            FROM nhan_vien n
            LEFT JOIN vai_tro v ON v.id = n.vai_tro_id
            ORDER BY n.trang_thai ASC, n.ten COLLATE NOCASE
            """
        ).fetchall()
        return [public_nhan_vien(dict(row)) for row in rows]
    finally:
        conn.close()


def get_nhan_vien(item_id: int) -> dict | None:
    conn = connect()
    try:
        row = conn.execute(
            """
            SELECT n.*, v.ten AS vai_tro_ten, v.ma AS vai_tro_ma
            FROM nhan_vien n
            LEFT JOIN vai_tro v ON v.id = n.vai_tro_id
            WHERE n.id = ?
            """,
            (item_id,),
        ).fetchone()
        return public_nhan_vien(dict(row)) if row else None
    finally:
        conn.close()


def create_nhan_vien(
    ma: str,
    ten: str,
    sdt: str = "",
    email: str = "",
    chuc_vu: str = "",
    vai_tro_id: int | None = None,
    trang_thai: str = "active",
    tai_khoan: str = "",
    mat_khau: str = "",
) -> dict:
    if not tai_khoan.strip() or not mat_khau:
        raise ValueError("Nhân viên cần tài khoản và mật khẩu đăng nhập.")
    conn = connect()
    try:
        now = _now()
        code = ma or _next_code(conn, "nhan_vien", "NV")
        cur = conn.execute(
            """
            INSERT INTO nhan_vien (
                ma, ten, sdt, email, chuc_vu, vai_tro_id, tai_khoan, mat_khau_hash,
                trang_thai, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                code,
                ten,
                sdt,
                email,
                chuc_vu,
                vai_tro_id,
                tai_khoan.strip(),
                hash_password(mat_khau),
                trang_thai,
                now,
                now,
            ),
        )
        conn.commit()
        return get_nhan_vien(cur.lastrowid) or {}
    except sqlite3.IntegrityError as exc:
        conn.rollback()
        raise DuplicateCode from exc
    finally:
        conn.close()


def update_nhan_vien(
    item_id: int,
    *,
    ma: str,
    ten: str,
    sdt: str,
    email: str,
    chuc_vu: str,
    vai_tro_id: int | None,
    trang_thai: str,
    tai_khoan: str,
    mat_khau: str = "",
) -> dict:
    if not tai_khoan.strip():
        raise ValueError("Tài khoản đăng nhập không được để trống.")
    conn = connect()
    try:
        if mat_khau:
            cur = conn.execute(
                """
                UPDATE nhan_vien
                SET ma = ?, ten = ?, sdt = ?, email = ?, chuc_vu = ?, vai_tro_id = ?,
                    tai_khoan = ?, mat_khau_hash = ?, trang_thai = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    ma,
                    ten,
                    sdt,
                    email,
                    chuc_vu,
                    vai_tro_id,
                    tai_khoan.strip(),
                    hash_password(mat_khau),
                    trang_thai,
                    _now(),
                    item_id,
                ),
            )
        else:
            cur = conn.execute(
                """
                UPDATE nhan_vien
                SET ma = ?, ten = ?, sdt = ?, email = ?, chuc_vu = ?, vai_tro_id = ?,
                    tai_khoan = ?, trang_thai = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    ma,
                    ten,
                    sdt,
                    email,
                    chuc_vu,
                    vai_tro_id,
                    tai_khoan.strip(),
                    trang_thai,
                    _now(),
                    item_id,
                ),
            )
        if cur.rowcount == 0:
            raise NotFound
        conn.commit()
        return get_nhan_vien(item_id) or {}
    except sqlite3.IntegrityError as exc:
        conn.rollback()
        raise DuplicateCode from exc
    finally:
        conn.close()


def delete_nhan_vien(item_id: int) -> None:
    conn = connect()
    try:
        cur = conn.execute("DELETE FROM nhan_vien WHERE id = ?", (item_id,))
        if cur.rowcount == 0:
            raise NotFound
        conn.commit()
    finally:
        conn.close()


def list_khach_hang() -> list[dict]:
    conn = connect()
    try:
        rows = conn.execute(
            "SELECT * FROM khach_hang ORDER BY ten COLLATE NOCASE, id DESC"
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def get_khach_hang(item_id: int) -> dict | None:
    conn = connect()
    try:
        row = conn.execute("SELECT * FROM khach_hang WHERE id = ?", (item_id,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def create_khach_hang(
    ma: str,
    ten: str,
    sdt: str,
    email: str = "",
    dia_chi: str = "",
    ghi_chu: str = "",
) -> dict:
    conn = connect()
    try:
        now = _now()
        code = ma or _next_code(conn, "khach_hang", "KH")
        cur = conn.execute(
            """
            INSERT INTO khach_hang (ma, ten, sdt, email, dia_chi, ghi_chu, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (code, ten, sdt, email, dia_chi, ghi_chu, now, now),
        )
        conn.commit()
        return dict(conn.execute("SELECT * FROM khach_hang WHERE id = ?", (cur.lastrowid,)).fetchone())
    except sqlite3.IntegrityError as exc:
        conn.rollback()
        raise DuplicateCode from exc
    finally:
        conn.close()


def update_khach_hang(
    item_id: int,
    *,
    ma: str,
    ten: str,
    sdt: str,
    email: str,
    dia_chi: str,
    ghi_chu: str,
) -> dict:
    conn = connect()
    try:
        cur = conn.execute(
            """
            UPDATE khach_hang
            SET ma = ?, ten = ?, sdt = ?, email = ?, dia_chi = ?, ghi_chu = ?, updated_at = ?
            WHERE id = ?
            """,
            (ma, ten, sdt, email, dia_chi, ghi_chu, _now(), item_id),
        )
        if cur.rowcount == 0:
            raise NotFound
        conn.commit()
        return dict(conn.execute("SELECT * FROM khach_hang WHERE id = ?", (item_id,)).fetchone())
    except sqlite3.IntegrityError as exc:
        conn.rollback()
        raise DuplicateCode from exc
    finally:
        conn.close()


def delete_khach_hang(item_id: int) -> None:
    conn = connect()
    try:
        cur = conn.execute("DELETE FROM khach_hang WHERE id = ?", (item_id,))
        if cur.rowcount == 0:
            raise NotFound
        conn.commit()
    finally:
        conn.close()


def list_vai_tro() -> list[dict]:
    conn = connect()
    try:
        roles = [dict(row) for row in conn.execute("SELECT * FROM vai_tro ORDER BY id").fetchall()]
        for role in roles:
            quyens = conn.execute(
                "SELECT quyen FROM vai_tro_quyen WHERE vai_tro_id = ? ORDER BY quyen",
                (role["id"],),
            ).fetchall()
            role["quyen"] = [row["quyen"] for row in quyens]
            role["so_nhan_vien"] = conn.execute(
                "SELECT COUNT(*) AS c FROM nhan_vien WHERE vai_tro_id = ?",
                (role["id"],),
            ).fetchone()["c"]
        return roles
    finally:
        conn.close()


def get_vai_tro(item_id: int) -> dict | None:
    conn = connect()
    try:
        row = conn.execute("SELECT * FROM vai_tro WHERE id = ?", (item_id,)).fetchone()
        if not row:
            return None
        role = dict(row)
        quyens = conn.execute(
            "SELECT quyen FROM vai_tro_quyen WHERE vai_tro_id = ? ORDER BY quyen",
            (item_id,),
        ).fetchall()
        role["quyen"] = [item["quyen"] for item in quyens]
        role["so_nhan_vien"] = conn.execute(
            "SELECT COUNT(*) AS c FROM nhan_vien WHERE vai_tro_id = ?",
            (item_id,),
        ).fetchone()["c"]
        return role
    finally:
        conn.close()


def create_vai_tro(ma: str, ten: str, mo_ta: str = "", quyen: list[str] | None = None) -> dict:
    conn = connect()
    try:
        now = _now()
        code = ma or _next_code(conn, "vai_tro", "VT")
        allowed = {key for key, _ in PERMISSIONS}
        keys = [item for item in (quyen or []) if item in allowed]
        cur = conn.execute(
            """
            INSERT INTO vai_tro (ma, ten, mo_ta, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (code, ten, mo_ta, now, now),
        )
        role_id = cur.lastrowid
        conn.executemany(
            "INSERT INTO vai_tro_quyen (vai_tro_id, quyen) VALUES (?, ?)",
            [(role_id, key) for key in keys],
        )
        conn.commit()
        return get_vai_tro(role_id) or {}
    except sqlite3.IntegrityError as exc:
        conn.rollback()
        raise DuplicateCode from exc
    finally:
        conn.close()


def update_vai_tro(
    item_id: int,
    *,
    ma: str,
    ten: str,
    mo_ta: str,
    quyen: list[str],
) -> dict:
    conn = connect()
    try:
        allowed = {key for key, _ in PERMISSIONS}
        keys = [item for item in quyen if item in allowed]
        cur = conn.execute(
            """
            UPDATE vai_tro SET ma = ?, ten = ?, mo_ta = ?, updated_at = ?
            WHERE id = ?
            """,
            (ma, ten, mo_ta, _now(), item_id),
        )
        if cur.rowcount == 0:
            raise NotFound
        conn.execute("DELETE FROM vai_tro_quyen WHERE vai_tro_id = ?", (item_id,))
        conn.executemany(
            "INSERT INTO vai_tro_quyen (vai_tro_id, quyen) VALUES (?, ?)",
            [(item_id, key) for key in keys],
        )
        conn.commit()
        return get_vai_tro(item_id) or {}
    except sqlite3.IntegrityError as exc:
        conn.rollback()
        raise DuplicateCode from exc
    finally:
        conn.close()


def delete_vai_tro(item_id: int) -> None:
    conn = connect()
    try:
        used = conn.execute(
            "SELECT COUNT(*) AS c FROM nhan_vien WHERE vai_tro_id = ?",
            (item_id,),
        ).fetchone()["c"]
        if used:
            raise ValueError("Không thể xóa vai trò đang được gán cho nhân viên.")
        cur = conn.execute("DELETE FROM vai_tro WHERE id = ?", (item_id,))
        if cur.rowcount == 0:
            raise NotFound
        conn.commit()
    finally:
        conn.close()


def settings_counts() -> dict[str, int]:
    conn = connect()
    try:
        return {
            "san_pham": conn.execute("SELECT COUNT(*) AS c FROM san_pham").fetchone()["c"],
            "nhan_vien": conn.execute("SELECT COUNT(*) AS c FROM nhan_vien").fetchone()["c"],
            "khach_hang": conn.execute("SELECT COUNT(*) AS c FROM khach_hang").fetchone()["c"],
            "vai_tro": conn.execute("SELECT COUNT(*) AS c FROM vai_tro").fetchone()["c"],
        }
    finally:
        conn.close()
