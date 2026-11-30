"""Full-stack HTTP server and REST API for SHAREGEAR (แชร์เกียร์)."""

from __future__ import annotations

import base64
import json
import mimetypes
import os
import re
import secrets
import sqlite3
from datetime import date, datetime, timedelta
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from db import (
    BASE_DIR,
    BOOKING_STATUSES,
    CATEGORIES,
    DEFAULT_DB_PATH,
    UPLOADS_DIR,
    get_connection,
    hash_password,
    init_db,
    verify_password,
)

PUBLIC_DIR = BASE_DIR / "public"
ALLOWED_LOCATIONS = [
    "กรุงเทพฯ",
    "เชียงใหม่",
    "ภูเก็ต",
    "ขอนแก่น",
    "ชลบุรี",
    "นนทบุรี",
]

DATA_URI_RE = re.compile(
    r"^data:image/(png|jpeg|jpg|webp|gif|svg\+xml);base64,([A-Za-z0-9+/=\s]+)$",
    re.IGNORECASE,
)


def _save_base64_image(data_uri: str, subfolder: str, prefix: str, uploads_root: Path) -> str:
    """Decode a base64 image data URI and store it safely under uploads_root/subfolder."""
    match = DATA_URI_RE.match(data_uri.strip())
    if not match:
        raise ValueError("รูปแบบไฟล์รูปภาพไม่ถูกต้อง (รองรับ PNG, JPG, WEBP, SVG)")
    ext_raw = match.group(1).lower()
    ext = "svg" if ext_raw == "svg+xml" else ("jpg" if ext_raw == "jpeg" else ext_raw)
    raw_bytes = base64.b64decode(match.group(2), validate=True)
    if len(raw_bytes) > 5 * 1024 * 1024:
        raise ValueError("ขนาดไฟล์รูปภาพต้องไม่เกิน 5 MB")

    target_dir = uploads_root / subfolder
    target_dir.mkdir(parents=True, exist_ok=True)
    filename = f"{prefix}_{secrets.token_hex(8)}.{ext}"
    (target_dir / filename).write_bytes(raw_bytes)
    return f"/uploads/{subfolder}/{filename}"


def _parse_iso_date(value: str) -> date:
    try:
        return date.fromisoformat(value.strip())
    except Exception as exc:
        raise ValueError(f"รูปแบบวันที่ไม่ถูกต้อง: {value}") from exc


def _row_to_gear(row: sqlite3.Row) -> dict[str, Any]:
    specs = []
    try:
        specs = json.loads(row["specs_json"] or "[]")
    except json.JSONDecodeError:
        specs = []
    cat_info = CATEGORIES.get(row["category"], {})
    return {
        "id": row["id"],
        "owner_id": row["owner_id"],
        "owner_name": row["owner_name"] if "owner_name" in row.keys() else "",
        "title": row["title"],
        "category": row["category"],
        "category_name": cat_info.get("name", row["category"]),
        "description": row["description"],
        "daily_price": row["daily_price"],
        "deposit_amount": row["deposit_amount"],
        "location": row["location"],
        "image_url": row["image_url"],
        "specs": specs,
        "rating": row["rating"],
        "is_active": bool(row["is_active"]),
        "created_at": row["created_at"],
    }


def _row_to_user(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "full_name": row["full_name"],
        "email": row["email"],
        "phone": row["phone"],
        "role": row["role"],
        "kyc_status": row["kyc_status"],
        "kyc_id_number": row["kyc_id_number"],
        "kyc_id_card_path": row["kyc_id_card_path"],
        "kyc_note": row["kyc_note"],
        "kyc_submitted_at": row["kyc_submitted_at"],
        "created_at": row["created_at"],
    }


def _row_to_booking(row: sqlite3.Row) -> dict[str, Any]:
    keys = row.keys()
    return {
        "id": row["id"],
        "gear_id": row["gear_id"],
        "gear_title": row["gear_title"] if "gear_title" in keys else "",
        "gear_category": row["gear_category"] if "gear_category" in keys else "",
        "gear_image": row["gear_image"] if "gear_image" in keys else "",
        "gear_location": row["gear_location"] if "gear_location" in keys else "",
        "renter_id": row["renter_id"],
        "renter_name": row["renter_name"] if "renter_name" in keys else "",
        "renter_email": row["renter_email"] if "renter_email" in keys else "",
        "renter_phone": row["renter_phone"] if "renter_phone" in keys else "",
        "renter_kyc_status": row["renter_kyc_status"] if "renter_kyc_status" in keys else "",
        "owner_id": row["owner_id"] if "owner_id" in keys else None,
        "owner_name": row["owner_name"] if "owner_name" in keys else "",
        "start_date": row["start_date"],
        "end_date": row["end_date"],
        "days": row["days"],
        "daily_price": row["daily_price"],
        "rental_total": row["rental_total"],
        "deposit_amount": row["deposit_amount"],
        "grand_total": row["grand_total"],
        "status": row["status"],
        "status_label": BOOKING_STATUSES.get(row["status"], row["status"]),
        "payment_slip_path": row["payment_slip_path"],
        "payment_submitted_at": row["payment_submitted_at"],
        "notes": row["notes"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


class ApiError(Exception):
    """Structured HTTP error returned as JSON."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


class ShareGearApp:
    """Application context holding DB and upload paths."""

    def __init__(
        self,
        db_path: Path | str = DEFAULT_DB_PATH,
        uploads_dir: Path = UPLOADS_DIR,
        public_dir: Path = PUBLIC_DIR,
    ):
        self.db_path = Path(db_path)
        self.uploads_dir = Path(uploads_dir)
        self.public_dir = Path(public_dir)
        init_db(self.db_path, seed=True)

    def get_user_by_token(self, conn: sqlite3.Connection, token: str | None) -> sqlite3.Row | None:
        if not token:
            return None
        row = conn.execute(
            """
            SELECT u.* FROM sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.token = ? AND s.expires_at > ?
            """,
            (token, datetime.now().isoformat(timespec="seconds")),
        ).fetchone()
        return row

    def require_user(
        self, conn: sqlite3.Connection, token: str | None, roles: tuple[str, ...] | None = None
    ) -> sqlite3.Row:
        user = self.get_user_by_token(conn, token)
        if not user:
            raise ApiError(HTTPStatus.UNAUTHORIZED, "กรุณาเข้าสู่ระบบก่อนดำเนินการ")
        if roles and user["role"] not in roles:
            raise ApiError(HTTPStatus.FORBIDDEN, "คุณไม่มีสิทธิ์เข้าถึงส่วนนี้")
        return user


def make_handler(app: ShareGearApp):
    """Bind a ShareGearApp instance to a BaseHTTPRequestHandler subclass."""

    class ShareGearHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:
            # Keep console logs clean and readable
            if os.environ.get("SHAREGEAR_QUIET") == "1":
                return
            super().log_message(format, *args)

        def _send_json(self, status: int, payload: Any) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _send_file(self, file_path: Path) -> None:
            if not file_path.exists() or not file_path.is_file():
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "ไม่พบไฟล์ที่ร้องขอ"})
                return
            mime, _ = mimetypes.guess_type(str(file_path))
            if file_path.suffix.lower() == ".svg":
                mime = "image/svg+xml"
            elif not mime:
                mime = "application/octet-stream"
            data = file_path.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", f"{mime}; charset=utf-8" if mime.startswith("text/") else mime)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0") or "0")
            if length <= 0:
                return {}
            if length > 10 * 1024 * 1024:
                raise ApiError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "ข้อมูลมีขนาดใหญ่เกินกำหนด")
            raw = self.rfile.read(length)
            try:
                parsed = json.loads(raw.decode("utf-8"))
                if not isinstance(parsed, dict):
                    raise ValueError("JSON root must be object")
                return parsed
            except Exception as exc:
                raise ApiError(HTTPStatus.BAD_REQUEST, "ข้อมูล JSON ไม่ถูกต้อง") from exc

        def _bearer_token(self) -> str | None:
            auth = self.headers.get("Authorization", "")
            if auth.lower().startswith("bearer "):
                return auth[7:].strip()
            return None

        def do_OPTIONS(self) -> None:
            self.send_response(HTTPStatus.NO_CONTENT)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            query = parse_qs(parsed.query)

            if path.startswith("/api/"):
                self._handle_api("GET", path, query)
                return

            if path.startswith("/uploads/"):
                rel = path[len("/uploads/"):].lstrip("/")
                target = (app.uploads_dir / rel).resolve()
                if not str(target).startswith(str(app.uploads_dir.resolve())):
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": "Forbidden"})
                    return
                self._send_file(target)
                return

            if path == "/" or path == "":
                self._send_file(app.public_dir / "index.html")
                return

            rel = path.lstrip("/")
            target = (app.public_dir / rel).resolve()
            if str(target).startswith(str(app.public_dir.resolve())) and target.is_file():
                self._send_file(target)
                return

            # SPA fallback to index.html for non-file routes
            if "." not in Path(path).name:
                self._send_file(app.public_dir / "index.html")
            else:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "ไม่พบไฟล์"})

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            self._handle_api("POST", parsed.path, parse_qs(parsed.query))

        def do_PUT(self) -> None:
            parsed = urlparse(self.path)
            self._handle_api("PUT", parsed.path, parse_qs(parsed.query))

        def do_DELETE(self) -> None:
            parsed = urlparse(self.path)
            self._handle_api("DELETE", parsed.path, parse_qs(parsed.query))

        def _handle_api(self, method: str, path: str, query: dict[str, list[str]]) -> None:
            conn = get_connection(app.db_path)
            try:
                token = self._bearer_token()

                if method == "GET" and path == "/api/health":
                    self._send_json(HTTPStatus.OK, {"ok": True, "service": "SHAREGEAR"})
                    return

                # ---------- AUTH ----------
                if method == "POST" and path == "/api/auth/register":
                    body = self._read_json()
                    full_name = str(body.get("full_name", "")).strip()
                    email = str(body.get("email", "")).strip().lower()
                    password = str(body.get("password", ""))
                    phone = str(body.get("phone", "")).strip()
                    role = str(body.get("role", "renter")).strip()

                    if not full_name or not email or len(password) < 6:
                        raise ApiError(
                            HTTPStatus.BAD_REQUEST,
                            "กรุณากรอกชื่อ อีเมล และรหัสผ่านอย่างน้อย 6 ตัวอักษร",
                        )
                    if role not in ("renter", "owner"):
                        raise ApiError(
                            HTTPStatus.BAD_REQUEST,
                            "บทบาทต้องเป็น ผู้เช่า (renter) หรือ ผู้ให้เช่า (owner) เท่านั้น",
                        )

                    existing = conn.execute(
                        "SELECT id FROM users WHERE email = ?", (email,)
                    ).fetchone()
                    if existing:
                        raise ApiError(HTTPStatus.CONFLICT, "อีเมลนี้ถูกใช้งานแล้ว")

                    now = datetime.now().isoformat(timespec="seconds")
                    cur = conn.execute(
                        """
                        INSERT INTO users (full_name, email, password_hash, phone, role, kyc_status, created_at)
                        VALUES (?, ?, ?, ?, ?, 'unverified', ?)
                        """,
                        (full_name, email, hash_password(password), phone, role, now),
                    )
                    user_id = cur.lastrowid
                    session_token = self._create_session(conn, user_id)
                    user_row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
                    self._send_json(
                        HTTPStatus.CREATED,
                        {"token": session_token, "user": _row_to_user(user_row)},
                    )
                    return

                if method == "POST" and path == "/api/auth/login":
                    body = self._read_json()
                    email = str(body.get("email", "")).strip().lower()
                    password = str(body.get("password", ""))
                    user_row = conn.execute(
                        "SELECT * FROM users WHERE email = ?", (email,)
                    ).fetchone()
                    if not user_row or not verify_password(password, user_row["password_hash"]):
                        raise ApiError(HTTPStatus.UNAUTHORIZED, "อีเมลหรือรหัสผ่านไม่ถูกต้อง")

                    session_token = self._create_session(conn, user_row["id"])
                    self._send_json(
                        HTTPStatus.OK,
                        {"token": session_token, "user": _row_to_user(user_row)},
                    )
                    return

                if method == "POST" and path == "/api/auth/logout":
                    if token:
                        conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
                    self._send_json(HTTPStatus.OK, {"ok": True})
                    return

                if method == "GET" and path == "/api/auth/me":
                    user = app.require_user(conn, token)
                    self._send_json(HTTPStatus.OK, {"user": _row_to_user(user)})
                    return

                if method == "POST" and path == "/api/kyc/submit":
                    user = app.require_user(conn, token)
                    body = self._read_json()
                    id_number = re.sub(r"\D", "", str(body.get("id_number", "")))
                    note = str(body.get("note", "")).strip()
                    id_card_image = str(body.get("id_card_image", "")).strip()

                    if len(id_number) != 13:
                        raise ApiError(
                            HTTPStatus.BAD_REQUEST,
                            "กรุณากรอกเลขบัตรประชาชน 13 หลักให้ถูกต้อง",
                        )
                    if not id_card_image:
                        raise ApiError(
                            HTTPStatus.BAD_REQUEST,
                            "กรุณาอัปโหลดรูปภาพบัตรประชาชนเพื่อยืนยันตัวตน",
                        )

                    try:
                        saved_path = _save_base64_image(
                            id_card_image, "kyc", f"kyc_{user['id']}", app.uploads_dir
                        )
                    except ValueError as err:
                        raise ApiError(HTTPStatus.BAD_REQUEST, str(err)) from err

                    now = datetime.now().isoformat(timespec="seconds")
                    conn.execute(
                        """
                        UPDATE users
                        SET kyc_status = 'pending',
                            kyc_id_number = ?,
                            kyc_id_card_path = ?,
                            kyc_note = ?,
                            kyc_submitted_at = ?
                        WHERE id = ?
                        """,
                        (id_number, saved_path, note or "รอเจ้าหน้าที่ตรวจสอบ", now, user["id"]),
                    )
                    updated = conn.execute("SELECT * FROM users WHERE id = ?", (user["id"],)).fetchone()
                    self._send_json(HTTPStatus.OK, {"user": _row_to_user(updated)})
                    return

                # ---------- GEAR CATALOG & CRUD ----------
                if method == "GET" and path == "/api/gear":
                    category = query.get("category", [""])[0].strip()
                    location = query.get("location", [""])[0].strip()
                    q = query.get("q", [""])[0].strip()
                    start_s = query.get("start_date", [""])[0].strip()
                    end_s = query.get("end_date", [""])[0].strip()

                    sql = """
                        SELECT g.*, u.full_name AS owner_name
                        FROM gear_items g
                        JOIN users u ON u.id = g.owner_id
                        WHERE g.is_active = 1
                    """
                    params: list[Any] = []
                    if category and category != "all":
                        sql += " AND g.category = ?"
                        params.append(category)
                    if location and location != "all":
                        sql += " AND g.location = ?"
                        params.append(location)
                    if q:
                        sql += " AND (g.title LIKE ? OR g.description LIKE ? OR g.location LIKE ?)"
                        like = f"%{q}%"
                        params.extend([like, like, like])

                    if start_s and end_s:
                        start_d = _parse_iso_date(start_s)
                        end_d = _parse_iso_date(end_s)
                        if end_d < start_d:
                            raise ApiError(
                                HTTPStatus.BAD_REQUEST, "วันที่คืนต้องไม่น้อยกว่าวันที่รับอุปกรณ์"
                            )
                        sql += """
                            AND g.id NOT IN (
                                SELECT b.gear_id FROM bookings b
                                WHERE b.status IN ('pending_payment', 'confirmed', 'active')
                                  AND b.start_date <= ? AND b.end_date >= ?
                            )
                        """
                        params.extend([end_d.isoformat(), start_d.isoformat()])

                    sql += " ORDER BY g.id DESC"
                    rows = conn.execute(sql, params).fetchall()
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "items": [_row_to_gear(r) for r in rows],
                            "categories": list(CATEGORIES.values()),
                            "locations": ALLOWED_LOCATIONS,
                        },
                    )
                    return

                gear_detail_match = re.fullmatch(r"/api/gear/(\d+)", path)
                if method == "GET" and gear_detail_match:
                    gear_id = int(gear_detail_match.group(1))
                    row = conn.execute(
                        """
                        SELECT g.*, u.full_name AS owner_name
                        FROM gear_items g
                        JOIN users u ON u.id = g.owner_id
                        WHERE g.id = ? AND g.is_active = 1
                        """,
                        (gear_id,),
                    ).fetchone()
                    if not row:
                        raise ApiError(HTTPStatus.NOT_FOUND, "ไม่พบอุปกรณ์ที่ต้องการ")

                    booked = conn.execute(
                        """
                        SELECT id, start_date, end_date, status
                        FROM bookings
                        WHERE gear_id = ? AND status IN ('pending_payment', 'confirmed', 'active')
                        ORDER BY start_date ASC
                        """,
                        (gear_id,),
                    ).fetchall()
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "item": _row_to_gear(row),
                            "booked_ranges": [dict(b) for b in booked],
                        },
                    )
                    return

                if method == "GET" and path == "/api/owner/gear":
                    user = app.require_user(conn, token, ("owner", "admin"))
                    if user["role"] == "admin":
                        rows = conn.execute(
                            """
                            SELECT g.*, u.full_name AS owner_name
                            FROM gear_items g JOIN users u ON u.id = g.owner_id
                            WHERE g.is_active = 1 ORDER BY g.id DESC
                            """
                        ).fetchall()
                    else:
                        rows = conn.execute(
                            """
                            SELECT g.*, u.full_name AS owner_name
                            FROM gear_items g JOIN users u ON u.id = g.owner_id
                            WHERE g.owner_id = ? AND g.is_active = 1 ORDER BY g.id DESC
                            """,
                            (user["id"],),
                        ).fetchall()
                    self._send_json(HTTPStatus.OK, {"items": [_row_to_gear(r) for r in rows]})
                    return

                if method == "GET" and path == "/api/owner/bookings":
                    user = app.require_user(conn, token, ("owner", "admin"))
                    sql = self._booking_select_sql()
                    if user["role"] == "admin":
                        rows = conn.execute(sql + " ORDER BY b.id DESC").fetchall()
                    else:
                        rows = conn.execute(
                            sql + " WHERE g.owner_id = ? ORDER BY b.id DESC",
                            (user["id"],),
                        ).fetchall()
                    self._send_json(HTTPStatus.OK, {"bookings": [_row_to_booking(r) for r in rows]})
                    return

                if method == "POST" and path == "/api/gear":
                    user = app.require_user(conn, token, ("owner", "admin"))
                    body = self._read_json()
                    item_data = self._validate_gear_payload(body, user["id"], app.uploads_dir)
                    now = datetime.now().isoformat(timespec="seconds")
                    cur = conn.execute(
                        """
                        INSERT INTO gear_items (
                            owner_id, title, category, description, daily_price, deposit_amount,
                            location, image_url, specs_json, rating, is_active, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 5.0, 1, ?)
                        """,
                        (
                            user["id"],
                            item_data["title"],
                            item_data["category"],
                            item_data["description"],
                            item_data["daily_price"],
                            item_data["deposit_amount"],
                            item_data["location"],
                            item_data["image_url"],
                            item_data["specs_json"],
                            now,
                        ),
                    )
                    created = conn.execute(
                        """
                        SELECT g.*, u.full_name AS owner_name
                        FROM gear_items g JOIN users u ON u.id = g.owner_id
                        WHERE g.id = ?
                        """,
                        (cur.lastrowid,),
                    ).fetchone()
                    self._send_json(HTTPStatus.CREATED, {"item": _row_to_gear(created)})
                    return

                if method == "PUT" and gear_detail_match:
                    user = app.require_user(conn, token, ("owner", "admin"))
                    gear_id = int(gear_detail_match.group(1))
                    existing = conn.execute(
                        "SELECT * FROM gear_items WHERE id = ? AND is_active = 1", (gear_id,)
                    ).fetchone()
                    if not existing:
                        raise ApiError(HTTPStatus.NOT_FOUND, "ไม่พบอุปกรณ์ที่ต้องการแก้ไข")
                    if user["role"] != "admin" and existing["owner_id"] != user["id"]:
                        raise ApiError(HTTPStatus.FORBIDDEN, "คุณไม่มีสิทธิ์แก้ไขอุปกรณ์ของผู้อื่น")

                    body = self._read_json()
                    item_data = self._validate_gear_payload(
                        body, user["id"], app.uploads_dir, fallback_image=existing["image_url"]
                    )
                    conn.execute(
                        """
                        UPDATE gear_items
                        SET title = ?, category = ?, description = ?, daily_price = ?,
                            deposit_amount = ?, location = ?, image_url = ?, specs_json = ?
                        WHERE id = ?
                        """,
                        (
                            item_data["title"],
                            item_data["category"],
                            item_data["description"],
                            item_data["daily_price"],
                            item_data["deposit_amount"],
                            item_data["location"],
                            item_data["image_url"],
                            item_data["specs_json"],
                            gear_id,
                        ),
                    )
                    updated = conn.execute(
                        """
                        SELECT g.*, u.full_name AS owner_name
                        FROM gear_items g JOIN users u ON u.id = g.owner_id
                        WHERE g.id = ?
                        """,
                        (gear_id,),
                    ).fetchone()
                    self._send_json(HTTPStatus.OK, {"item": _row_to_gear(updated)})
                    return

                if method == "DELETE" and gear_detail_match:
                    user = app.require_user(conn, token, ("owner", "admin"))
                    gear_id = int(gear_detail_match.group(1))
                    existing = conn.execute(
                        "SELECT * FROM gear_items WHERE id = ? AND is_active = 1", (gear_id,)
                    ).fetchone()
                    if not existing:
                        raise ApiError(HTTPStatus.NOT_FOUND, "ไม่พบอุปกรณ์ที่ต้องการลบ")
                    if user["role"] != "admin" and existing["owner_id"] != user["id"]:
                        raise ApiError(HTTPStatus.FORBIDDEN, "คุณไม่มีสิทธิ์ลบอุปกรณ์ของผู้อื่น")

                    busy = conn.execute(
                        """
                        SELECT COUNT(*) FROM bookings
                        WHERE gear_id = ? AND status IN ('pending_payment', 'confirmed', 'active')
                        """,
                        (gear_id,),
                    ).fetchone()[0]
                    if busy > 0:
                        raise ApiError(
                            HTTPStatus.CONFLICT,
                            "ไม่สามารถลบอุปกรณ์ได้ เนื่องจากยังมีรายการจองที่ดำเนินการอยู่",
                        )

                    conn.execute("UPDATE gear_items SET is_active = 0 WHERE id = ?", (gear_id,))
                    self._send_json(HTTPStatus.OK, {"ok": True, "deleted_id": gear_id})
                    return

                # ---------- BOOKINGS ----------
                if method == "GET" and path == "/api/bookings/my":
                    user = app.require_user(conn, token)
                    rows = conn.execute(
                        self._booking_select_sql() + " WHERE b.renter_id = ? ORDER BY b.id DESC",
                        (user["id"],),
                    ).fetchall()
                    self._send_json(HTTPStatus.OK, {"bookings": [_row_to_booking(r) for r in rows]})
                    return

                if method == "POST" and path == "/api/bookings":
                    user = app.require_user(conn, token)
                    body = self._read_json()
                    gear_id = int(body.get("gear_id", 0) or 0)
                    start_s = str(body.get("start_date", "")).strip()
                    end_s = str(body.get("end_date", "")).strip()
                    notes = str(body.get("notes", "")).strip()

                    if not gear_id or not start_s or not end_s:
                        raise ApiError(
                            HTTPStatus.BAD_REQUEST, "กรุณาเลือกอุปกรณ์และวันที่ต้องการเช่าให้ครบถ้วน"
                        )
                    start_d = _parse_iso_date(start_s)
                    end_d = _parse_iso_date(end_s)
                    if end_d < start_d:
                        raise ApiError(HTTPStatus.BAD_REQUEST, "วันที่คืนต้องไม่ก่อนวันที่รับอุปกรณ์")
                    if start_d < date.today():
                        raise ApiError(HTTPStatus.BAD_REQUEST, "ไม่สามารถจองวันที่ย้อนหลังได้")

                    days = (end_d - start_d).days + 1
                    if days > 60:
                        raise ApiError(HTTPStatus.BAD_REQUEST, "ระยะเวลาเช่าต่อครั้งต้องไม่เกิน 60 วัน")

                    conn.execute("BEGIN IMMEDIATE")
                    try:
                        gear = conn.execute(
                            "SELECT * FROM gear_items WHERE id = ? AND is_active = 1", (gear_id,)
                        ).fetchone()
                        if not gear:
                            raise ApiError(HTTPStatus.NOT_FOUND, "ไม่พบอุปกรณ์ที่ต้องการจอง")
                        if gear["owner_id"] == user["id"] and user["role"] != "admin":
                            raise ApiError(
                                HTTPStatus.BAD_REQUEST,
                                "ไม่สามารถจองอุปกรณ์ของตนเองได้ กรุณาใช้บัญชีผู้เช่า",
                            )

                        overlap = conn.execute(
                            """
                            SELECT id, start_date, end_date FROM bookings
                            WHERE gear_id = ?
                              AND status IN ('pending_payment', 'confirmed', 'active')
                              AND start_date <= ? AND end_date >= ?
                            LIMIT 1
                            """,
                            (gear_id, end_d.isoformat(), start_d.isoformat()),
                        ).fetchone()
                        if overlap:
                            raise ApiError(
                                HTTPStatus.CONFLICT,
                                f"ช่วงวันที่ {start_d.isoformat()} ถึง {end_d.isoformat()} มีคิวจองซ้อนทับกับรายการอื่นแล้ว",
                            )

                        daily_price = int(gear["daily_price"])
                        deposit_amount = int(gear["deposit_amount"])
                        rental_total = daily_price * days
                        grand_total = rental_total + deposit_amount
                        now = datetime.now().isoformat(timespec="seconds")

                        cur = conn.execute(
                            """
                            INSERT INTO bookings (
                                gear_id, renter_id, start_date, end_date, days,
                                daily_price, rental_total, deposit_amount, grand_total,
                                status, notes, created_at, updated_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending_payment', ?, ?, ?)
                            """,
                            (
                                gear_id,
                                user["id"],
                                start_d.isoformat(),
                                end_d.isoformat(),
                                days,
                                daily_price,
                                rental_total,
                                deposit_amount,
                                grand_total,
                                notes,
                                now,
                                now,
                            ),
                        )
                        booking_id = cur.lastrowid
                        conn.execute("COMMIT")
                    except Exception:
                        if conn.in_transaction:
                            conn.execute("ROLLBACK")
                        raise

                    created = conn.execute(
                        self._booking_select_sql() + " WHERE b.id = ?", (booking_id,)
                    ).fetchone()
                    self._send_json(HTTPStatus.CREATED, {"booking": _row_to_booking(created)})
                    return

                slip_match = re.fullmatch(r"/api/bookings/(\d+)/slip", path)
                if method == "POST" and slip_match:
                    user = app.require_user(conn, token)
                    booking_id = int(slip_match.group(1))
                    booking = conn.execute(
                        "SELECT * FROM bookings WHERE id = ?", (booking_id,)
                    ).fetchone()
                    if not booking:
                        raise ApiError(HTTPStatus.NOT_FOUND, "ไม่พบรายการจอง")
                    if user["role"] != "admin" and booking["renter_id"] != user["id"]:
                        raise ApiError(HTTPStatus.FORBIDDEN, "ไม่มีสิทธิ์อัปโหลดสลิปสำหรับรายการนี้")
                    if booking["status"] != "pending_payment":
                        raise ApiError(
                            HTTPStatus.BAD_REQUEST,
                            "สามารถอัปโหลดสลิปได้เฉพาะรายการที่รอชำระเงินเท่านั้น",
                        )

                    body = self._read_json()
                    slip_image = str(body.get("slip_image", "")).strip()
                    if not slip_image:
                        raise ApiError(HTTPStatus.BAD_REQUEST, "กรุณาแนบรูปสลิปโอนเงิน")
                    try:
                        saved_path = _save_base64_image(
                            slip_image, "slips", f"slip_{booking_id}", app.uploads_dir
                        )
                    except ValueError as err:
                        raise ApiError(HTTPStatus.BAD_REQUEST, str(err)) from err

                    now = datetime.now().isoformat(timespec="seconds")
                    conn.execute(
                        """
                        UPDATE bookings
                        SET payment_slip_path = ?, payment_submitted_at = ?, updated_at = ?
                        WHERE id = ?
                        """,
                        (saved_path, now, now, booking_id),
                    )
                    updated = conn.execute(
                        self._booking_select_sql() + " WHERE b.id = ?", (booking_id,)
                    ).fetchone()
                    self._send_json(HTTPStatus.OK, {"booking": _row_to_booking(updated)})
                    return

                status_match = re.fullmatch(r"/api/bookings/(\d+)/status", path)
                if method == "POST" and status_match:
                    user = app.require_user(conn, token)
                    booking_id = int(status_match.group(1))
                    body = self._read_json()
                    next_status = str(body.get("status", "")).strip()

                    booking = conn.execute(
                        """
                        SELECT b.*, g.owner_id
                        FROM bookings b
                        JOIN gear_items g ON g.id = b.gear_id
                        WHERE b.id = ?
                        """,
                        (booking_id,),
                    ).fetchone()
                    if not booking:
                        raise ApiError(HTTPStatus.NOT_FOUND, "ไม่พบรายการจอง")

                    curr = booking["status"]
                    allowed_transitions = {
                        "pending_payment": ("confirmed", "cancelled"),
                        "confirmed": ("active", "cancelled"),
                        "active": ("completed",),
                        "completed": (),
                        "cancelled": (),
                    }
                    if next_status not in allowed_transitions.get(curr, ()):
                        raise ApiError(
                            HTTPStatus.BAD_REQUEST,
                            f"ไม่สามารถเปลี่ยนสถานะจาก '{BOOKING_STATUSES.get(curr)}' เป็น '{BOOKING_STATUSES.get(next_status, next_status)}' ได้",
                        )

                    if next_status == "confirmed":
                        if user["role"] != "admin":
                            raise ApiError(
                                HTTPStatus.FORBIDDEN,
                                "เฉพาะผู้ดูแลระบบ (Admin) เท่านั้นที่อนุมัติสลิปและยืนยันการจองได้",
                            )
                    elif next_status == "active":
                        if user["role"] != "admin" and booking["owner_id"] != user["id"]:
                            raise ApiError(
                                HTTPStatus.FORBIDDEN,
                                "เฉพาะเจ้าของอุปกรณ์หรือผู้ดูแลระบบเท่านั้นที่เริ่มสถานะกำลังใช้งานได้",
                            )
                    elif next_status == "completed":
                        if user["role"] != "admin":
                            raise ApiError(
                                HTTPStatus.FORBIDDEN,
                                "เฉพาะผู้ดูแลระบบ (Admin) เท่านั้นที่ยืนยันการคืนอุปกรณ์และคืนค่ามัดจำได้",
                            )
                    elif next_status == "cancelled":
                        if user["role"] != "admin" and booking["renter_id"] != user["id"]:
                            raise ApiError(HTTPStatus.FORBIDDEN, "คุณไม่มีสิทธิ์ยกเลิกรายการนี้")

                    now = datetime.now().isoformat(timespec="seconds")
                    conn.execute(
                        "UPDATE bookings SET status = ?, updated_at = ? WHERE id = ?",
                        (next_status, now, booking_id),
                    )
                    updated = conn.execute(
                        self._booking_select_sql() + " WHERE b.id = ?", (booking_id,)
                    ).fetchone()
                    self._send_json(HTTPStatus.OK, {"booking": _row_to_booking(updated)})
                    return

                # ---------- ADMIN DASHBOARD ----------
                if method == "GET" and path == "/api/admin/overview":
                    app.require_user(conn, token, ("admin",))
                    total_bookings = conn.execute("SELECT COUNT(*) FROM bookings").fetchone()[0]
                    total_gear = conn.execute(
                        "SELECT COUNT(*) FROM gear_items WHERE is_active = 1"
                    ).fetchone()[0]
                    total_users = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
                    pending_kyc_count = conn.execute(
                        "SELECT COUNT(*) FROM users WHERE kyc_status = 'pending'"
                    ).fetchone()[0]

                    total_revenue = conn.execute(
                        """
                        SELECT COALESCE(SUM(rental_total), 0)
                        FROM bookings
                        WHERE status IN ('confirmed', 'active', 'completed')
                        """
                    ).fetchone()[0]
                    held_deposit = conn.execute(
                        """
                        SELECT COALESCE(SUM(deposit_amount), 0)
                        FROM bookings
                        WHERE status IN ('confirmed', 'active')
                        """
                    ).fetchone()[0]
                    refunded_deposit = conn.execute(
                        """
                        SELECT COALESCE(SUM(deposit_amount), 0)
                        FROM bookings
                        WHERE status = 'completed'
                        """
                    ).fetchone()[0]

                    status_rows = conn.execute(
                        "SELECT status, COUNT(*) AS cnt FROM bookings GROUP BY status"
                    ).fetchall()
                    bookings_by_status = {k: 0 for k in BOOKING_STATUSES}
                    for r in status_rows:
                        bookings_by_status[r["status"]] = r["cnt"]

                    cat_rows = conn.execute(
                        """
                        SELECT g.category, COUNT(b.id) AS booking_count,
                               COALESCE(SUM(CASE WHEN b.status IN ('confirmed', 'active', 'completed') THEN b.rental_total ELSE 0 END), 0) AS revenue
                        FROM gear_items g
                        LEFT JOIN bookings b ON b.gear_id = g.id
                        WHERE g.is_active = 1
                        GROUP BY g.category
                        """
                    ).fetchall()
                    revenue_by_category = [
                        {
                            "category": r["category"],
                            "category_name": CATEGORIES.get(r["category"], {}).get("name", r["category"]),
                            "booking_count": r["booking_count"],
                            "revenue": r["revenue"],
                        }
                        for r in cat_rows
                    ]

                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "total_bookings": total_bookings,
                            "total_gear": total_gear,
                            "total_users": total_users,
                            "pending_kyc_count": pending_kyc_count,
                            "total_revenue": total_revenue,
                            "held_deposit": held_deposit,
                            "refunded_deposit": refunded_deposit,
                            "bookings_by_status": bookings_by_status,
                            "revenue_by_category": revenue_by_category,
                        },
                    )
                    return

                if method == "GET" and path == "/api/admin/bookings":
                    app.require_user(conn, token, ("admin",))
                    status_filter = query.get("status", [""])[0].strip()
                    sql = self._booking_select_sql()
                    params: list[Any] = []
                    if status_filter and status_filter != "all":
                        sql += " WHERE b.status = ?"
                        params.append(status_filter)
                    sql += " ORDER BY b.id DESC"
                    rows = conn.execute(sql, params).fetchall()
                    self._send_json(HTTPStatus.OK, {"bookings": [_row_to_booking(r) for r in rows]})
                    return

                if method == "GET" and path == "/api/admin/kyc":
                    app.require_user(conn, token, ("admin",))
                    kyc_filter = query.get("status", [""])[0].strip()
                    sql = "SELECT * FROM users"
                    params: list[Any] = []
                    if kyc_filter and kyc_filter != "all":
                        sql += " WHERE kyc_status = ?"
                        params.append(kyc_filter)
                    sql += """
                        ORDER BY CASE kyc_status
                            WHEN 'pending' THEN 1
                            WHEN 'unverified' THEN 2
                            WHEN 'rejected' THEN 3
                            ELSE 4
                        END, id DESC
                    """
                    rows = conn.execute(sql, params).fetchall()
                    self._send_json(HTTPStatus.OK, {"users": [_row_to_user(r) for r in rows]})
                    return

                kyc_action_match = re.fullmatch(r"/api/admin/kyc/(\d+)", path)
                if method == "POST" and kyc_action_match:
                    app.require_user(conn, token, ("admin",))
                    target_uid = int(kyc_action_match.group(1))
                    body = self._read_json()
                    action = str(body.get("action", "")).strip()
                    note = str(body.get("note", "")).strip()

                    if action not in ("approve", "reject"):
                        raise ApiError(HTTPStatus.BAD_REQUEST, "action ต้องเป็น approve หรือ reject")
                    target_user = conn.execute(
                        "SELECT * FROM users WHERE id = ?", (target_uid,)
                    ).fetchone()
                    if not target_user:
                        raise ApiError(HTTPStatus.NOT_FOUND, "ไม่พบผู้ใช้งาน")

                    new_status = "approved" if action == "approve" else "rejected"
                    default_note = (
                        "อนุมัติยืนยันตัวตนเรียบร้อย" if action == "approve" else "เอกสารไม่ชัดเจน กรุณาส่งใหม่"
                    )
                    conn.execute(
                        "UPDATE users SET kyc_status = ?, kyc_note = ? WHERE id = ?",
                        (new_status, note or default_note, target_uid),
                    )
                    updated = conn.execute(
                        "SELECT * FROM users WHERE id = ?", (target_uid,)
                    ).fetchone()
                    self._send_json(HTTPStatus.OK, {"user": _row_to_user(updated)})
                    return

                raise ApiError(HTTPStatus.NOT_FOUND, f"ไม่พบ API endpoint: {method} {path}")

            except ApiError as err:
                self._send_json(err.status, {"error": err.message})
            except ValueError as err:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(err)})
            except Exception as exc:
                self._send_json(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    {"error": f"เกิดข้อผิดพลาดภายในระบบ: {exc}"},
                )
            finally:
                conn.close()

        def _create_session(self, conn: sqlite3.Connection, user_id: int) -> str:
            token = secrets.token_urlsafe(32)
            now = datetime.now()
            expires = now + timedelta(days=7)
            conn.execute(
                "INSERT INTO sessions (token, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
                (
                    token,
                    user_id,
                    now.isoformat(timespec="seconds"),
                    expires.isoformat(timespec="seconds"),
                ),
            )
            return token

        def _booking_select_sql(self) -> str:
            return """
                SELECT b.*,
                       g.title AS gear_title,
                       g.category AS gear_category,
                       g.image_url AS gear_image,
                       g.location AS gear_location,
                       g.owner_id AS owner_id,
                       o.full_name AS owner_name,
                       r.full_name AS renter_name,
                       r.email AS renter_email,
                       r.phone AS renter_phone,
                       r.kyc_status AS renter_kyc_status
                FROM bookings b
                JOIN gear_items g ON g.id = b.gear_id
                JOIN users o ON o.id = g.owner_id
                JOIN users r ON r.id = b.renter_id
            """

        def _validate_gear_payload(
            self,
            body: dict[str, Any],
            user_id: int,
            uploads_root: Path,
            fallback_image: str = "/assets/gear-tent.svg",
        ) -> dict[str, Any]:
            title = str(body.get("title", "")).strip()
            category = str(body.get("category", "")).strip()
            description = str(body.get("description", "")).strip()
            location = str(body.get("location", "")).strip() or "กรุงเทพฯ"

            try:
                daily_price = int(body.get("daily_price", 0))
                deposit_amount = int(body.get("deposit_amount", 0))
            except (TypeError, ValueError) as exc:
                raise ApiError(HTTPStatus.BAD_REQUEST, "ราคาเช่าและค่ามัดจำต้องเป็นตัวเลข") from exc

            if not title or category not in CATEGORIES:
                raise ApiError(HTTPStatus.BAD_REQUEST, "กรุณาระบุชื่ออุปกรณ์และหมวดหมู่ให้ถูกต้อง")
            if daily_price <= 0 or deposit_amount < 0:
                raise ApiError(
                    HTTPStatus.BAD_REQUEST, "ราคาเช่า/วัน ต้องมากกว่า 0 และค่ามัดจำต้องไม่ติดลบ"
                )

            specs_raw = body.get("specs", [])
            if isinstance(specs_raw, str):
                specs = [s.strip() for s in specs_raw.split(",") if s.strip()]
            elif isinstance(specs_raw, list):
                specs = [str(s).strip() for s in specs_raw if str(s).strip()]
            else:
                specs = []

            default_by_cat = {
                "camping": "/assets/gear-tent.svg",
                "camera": "/assets/gear-camera.svg",
                "tools": "/assets/gear-drill.svg",
                "fashion": "/assets/gear-gown.svg",
            }
            image_url = str(body.get("image_url", "")).strip() or fallback_image or default_by_cat[category]
            image_data = str(body.get("image_data", "")).strip()
            if image_data:
                image_url = _save_base64_image(image_data, "gear", f"gear_{user_id}", uploads_root)

            return {
                "title": title,
                "category": category,
                "description": description or "อุปกรณ์คุณภาพพร้อมใช้งาน ตรวจสอบสภาพก่อนส่งมอบทุกครั้ง",
                "daily_price": daily_price,
                "deposit_amount": deposit_amount,
                "location": location,
                "image_url": image_url,
                "specs_json": json.dumps(specs[:6], ensure_ascii=False),
            }

    return ShareGearHandler


def create_server(
    host: str = "127.0.0.1",
    port: int = 8080,
    db_path: Path | str = DEFAULT_DB_PATH,
    uploads_dir: Path = UPLOADS_DIR,
    public_dir: Path = PUBLIC_DIR,
) -> ThreadingHTTPServer:
    """Create a configured ThreadingHTTPServer instance."""
    app = ShareGearApp(db_path=db_path, uploads_dir=uploads_dir, public_dir=public_dir)
    handler_cls = make_handler(app)
    return ThreadingHTTPServer((host, port), handler_cls)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    host = os.environ.get("HOST", "127.0.0.1")
    server = create_server(host=host, port=port)
    print(f"SHAREGEAR server running at http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down SHAREGEAR server...")
        server.server_close()
