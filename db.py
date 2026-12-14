"""SQLite database initialization, password helpers, and seed data for SHAREGEAR."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DB_PATH = BASE_DIR / "sharegear.db"
UPLOADS_DIR = BASE_DIR / "uploads"

CATEGORIES = {
    "camping": {
        "id": "camping",
        "name": "อุปกรณ์แคมป์ปิ้ง",
        "tagline": "ยืมได้ทุกอย่าง เที่ยวสนุกไม่ต้องกังวล",
    },
    "camera": {
        "id": "camera",
        "name": "กล้อง & เลนส์",
        "tagline": "ใช้เลนส์โปร ถ่ายรูปสวยจุใจ",
    },
    "tools": {
        "id": "tools",
        "name": "เครื่องมือช่างเฉพาะทาง",
        "tagline": "ซ่อมแซม ต่อเติม ง่ายกว่าที่คิด",
    },
    "fashion": {
        "id": "fashion",
        "name": "แฟชั่น & ชุดออกงาน",
        "tagline": "ลุคสวย มั่นใจ ทุกโอกาสสำคัญ",
    },
}

BOOKING_STATUSES = {
    "pending_payment": "รอชำระเงิน",
    "confirmed": "ยืนยันการจอง",
    "active": "กำลังใช้งาน",
    "completed": "คืนของเรียบร้อย (คืนค่ามัดจำ)",
    "cancelled": "ยกเลิก",
}


def hash_password(password: str, salt: str | None = None) -> str:
    """Hash a password using PBKDF2-HMAC-SHA256 with a random salt."""
    if salt is None:
        salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000
    ).hex()
    return f"{salt}${digest}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a password against a stored salt$hash string."""
    if "$" not in stored_hash:
        return False
    salt, expected = stored_hash.split("$", 1)
    candidate = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000
    ).hex()
    return hmac.compare_digest(candidate, expected)


def get_connection(db_path: Path | str = DEFAULT_DB_PATH) -> sqlite3.Connection:
    """Create a SQLite connection with row factory and foreign keys enabled."""
    conn = sqlite3.connect(str(db_path), timeout=15.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    return conn


def init_db(db_path: Path | str = DEFAULT_DB_PATH, seed: bool = True) -> None:
    """Create tables if missing and optionally populate mock data on empty DB."""
    conn = get_connection(db_path)
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                full_name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                phone TEXT NOT NULL DEFAULT '',
                role TEXT NOT NULL CHECK(role IN ('renter', 'owner', 'admin')),
                kyc_status TEXT NOT NULL DEFAULT 'unverified'
                    CHECK(kyc_status IN ('unverified', 'pending', 'approved', 'rejected')),
                kyc_id_number TEXT NOT NULL DEFAULT '',
                kyc_id_card_path TEXT NOT NULL DEFAULT '',
                kyc_note TEXT NOT NULL DEFAULT '',
                kyc_submitted_at TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS gear_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                owner_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                title TEXT NOT NULL,
                category TEXT NOT NULL CHECK(category IN ('camping', 'camera', 'tools', 'fashion')),
                description TEXT NOT NULL DEFAULT '',
                daily_price INTEGER NOT NULL CHECK(daily_price > 0),
                deposit_amount INTEGER NOT NULL CHECK(deposit_amount >= 0),
                location TEXT NOT NULL,
                image_url TEXT NOT NULL,
                specs_json TEXT NOT NULL DEFAULT '[]',
                rating REAL NOT NULL DEFAULT 4.9,
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS bookings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                gear_id INTEGER NOT NULL REFERENCES gear_items(id) ON DELETE CASCADE,
                renter_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                start_date TEXT NOT NULL,
                end_date TEXT NOT NULL,
                days INTEGER NOT NULL CHECK(days > 0),
                daily_price INTEGER NOT NULL,
                rental_total INTEGER NOT NULL,
                deposit_amount INTEGER NOT NULL,
                grand_total INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending_payment'
                    CHECK(status IN ('pending_payment', 'confirmed', 'active', 'completed', 'cancelled')),
                payment_slip_path TEXT NOT NULL DEFAULT '',
                payment_submitted_at TEXT NOT NULL DEFAULT '',
                notes TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_bookings_gear_dates
                ON bookings (gear_id, start_date, end_date, status);
            CREATE INDEX IF NOT EXISTS idx_gear_category_location
                ON gear_items (category, location, is_active);
            """
        )

        if seed:
            user_count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            if user_count == 0:
                _seed_mock_data(conn)
    finally:
        conn.close()


def _write_sample_upload_svgs() -> None:
    """Create sample SVG documents for demo KYC ID card and payment slip previews."""
    kyc_dir = UPLOADS_DIR / "kyc"
    slips_dir = UPLOADS_DIR / "slips"
    kyc_dir.mkdir(parents=True, exist_ok=True)
    slips_dir.mkdir(parents=True, exist_ok=True)

    sample_kyc = kyc_dir / "demo_id_pending.svg"
    if not sample_kyc.exists():
        sample_kyc.write_text(
            """<svg xmlns="http://www.w3.org/2000/svg" width="520" height="320" viewBox="0 0 520 320">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#e0f2fe"/>
      <stop offset="100%" stop-color="#dcfce7"/>
    </linearGradient>
  </defs>
  <rect width="520" height="320" rx="18" fill="url(#bg)" stroke="#065f46" stroke-width="3"/>
  <rect x="0" y="0" width="520" height="58" rx="18" fill="#064e3b"/>
  <text x="24" y="36" fill="#a3e635" font-family="sans-serif" font-size="18" font-weight="bold">THAI NATIONAL ID CARD (SAMPLE KYC)</text>
  <rect x="28" y="84" width="120" height="148" rx="12" fill="#bbf7d0" stroke="#047857" stroke-width="2"/>
  <circle cx="88" cy="134" r="28" fill="#065f46"/>
  <path d="M48 214 C48 180, 128 180, 128 214" fill="#065f46"/>
  <text x="172" y="106" fill="#064e3b" font-family="sans-serif" font-size="15" font-weight="bold">เลขประจำตัว: 1-1004-00982-45-1</text>
  <text x="172" y="140" fill="#0f172a" font-family="sans-serif" font-size="18" font-weight="bold">ชื่อ-สกุล: น.ส. พิมพ์ชนก รักษ์โลก</text>
  <text x="172" y="172" fill="#334155" font-family="sans-serif" font-size="14">วันเกิด: 14 พ.ค. 2541</text>
  <text x="172" y="204" fill="#334155" font-family="sans-serif" font-size="14">ที่อยู่: เขตวัฒนา กรุงเทพมหานคร</text>
  <rect x="172" y="232" width="310" height="36" rx="8" fill="#ecfdf5" stroke="#84cc16"/>
  <text x="188" y="255" fill="#065f46" font-family="sans-serif" font-size="13" font-weight="bold">เอกสารตัวอย่างสำหรับทดสอบระบบอนุมัติ KYC</text>
</svg>""",
            encoding="utf-8",
        )

    sample_slip = slips_dir / "demo_slip_01.svg"
    if not sample_slip.exists():
        sample_slip.write_text(
            """<svg xmlns="http://www.w3.org/2000/svg" width="420" height="520" viewBox="0 0 420 520">
  <rect width="420" height="520" rx="20" fill="#ffffff" stroke="#cbd5e1" stroke-width="2"/>
  <rect x="0" y="0" width="420" height="84" rx="20" fill="#064e3b"/>
  <text x="210" y="38" text-anchor="middle" fill="#a3e635" font-family="sans-serif" font-size="20" font-weight="bold">SHAREGEAR PAY</text>
  <text x="210" y="64" text-anchor="middle" fill="#ffffff" font-family="sans-serif" font-size="13">สลิปโอนเงินพร้อมเพย์ (ตัวอย่างตรวจสอบ)</text>
  <circle cx="210" cy="136" r="28" fill="#dcfce7" stroke="#84cc16" stroke-width="3"/>
  <path d="M196 136 L206 146 L226 124" fill="none" stroke="#065f46" stroke-width="4" stroke-linecap="round"/>
  <text x="210" y="190" text-anchor="middle" fill="#064e3b" font-family="sans-serif" font-size="22" font-weight="bold">โอนเงินสำเร็จ</text>
  <text x="210" y="220" text-anchor="middle" fill="#64748b" font-family="sans-serif" font-size="13">Ref: SG-2026-884192</text>
  <line x1="36" y1="246" x2="384" y2="246" stroke="#e2e8f0" stroke-dasharray="6 4"/>
  <text x="40" y="284" fill="#64748b" font-family="sans-serif" font-size="14">ผู้โอน</text>
  <text x="380" y="284" text-anchor="end" fill="#0f172a" font-family="sans-serif" font-size="14" font-weight="bold">คุณธนวัฒน์ สุขสันต์</text>
  <text x="40" y="320" fill="#64748b" font-family="sans-serif" font-size="14">ผู้รับเงิน</text>
  <text x="380" y="320" text-anchor="end" fill="#064e3b" font-family="sans-serif" font-size="14" font-weight="bold">บจก. แชร์เกียร์ เอสโครว์</text>
  <text x="40" y="356" fill="#64748b" font-family="sans-serif" font-size="14">จำนวนเงิน</text>
  <text x="380" y="356" text-anchor="end" fill="#ea580c" font-family="sans-serif" font-size="20" font-weight="bold">฿ 4,350.00</text>
  <rect x="36" y="400" width="348" height="80" rx="12" fill="#f8fafc" stroke="#e2e8f0"/>
  <text x="210" y="434" text-anchor="middle" fill="#065f46" font-family="sans-serif" font-size="13" font-weight="bold">ระบบ Escrow คุ้มครองค่ามัดจำ 100%</text>
  <text x="210" y="458" text-anchor="middle" fill="#64748b" font-family="sans-serif" font-size="12">คืนค่ามัดจำอัตโนมัติเมื่อคืนอุปกรณ์ครบถ้วน</text>
</svg>""",
            encoding="utf-8",
        )


def _seed_mock_data(conn: sqlite3.Connection) -> None:
    _write_sample_upload_svgs()
    now = datetime.now().isoformat(timespec="seconds")
    today = date.today()

    users = [
        (
            "กรกวรรษ ผู้ดูแลระบบ",
            "admin@sharegear.co",
            hash_password("admin123"),
            "081-999-0001",
            "admin",
            "approved",
            "1100500112233",
            "",
            "ผู้ดูแลระบบหลัก",
            now,
            now,
        ),
        (
            "กฤตเมธ เจ้าของอุปกรณ์",
            "owner@sharegear.co",
            hash_password("owner123"),
            "089-456-7890",
            "owner",
            "approved",
            "1100800345612",
            "/uploads/kyc/demo_id_pending.svg",
            "ยืนยันตัวตนเรียบร้อย",
            now,
            now,
        ),
        (
            "ธนวัฒน์ นักเช่ามือโปร",
            "renter@sharegear.co",
            hash_password("renter123"),
            "086-123-4567",
            "renter",
            "approved",
            "1509900441122",
            "/uploads/kyc/demo_id_pending.svg",
            "ผ่านการตรวจสอบ KYC",
            now,
            now,
        ),
        (
            "พิมพ์ชนก รักษ์โลก",
            "pim@sharegear.co",
            hash_password("pim1234"),
            "092-334-5566",
            "renter",
            "pending",
            "1100400982451",
            "/uploads/kyc/demo_id_pending.svg",
            "รอเจ้าหน้าที่ตรวจสอบภาพบัตรประชาชน",
            now,
            now,
        ),
    ]

    conn.executemany(
        """
        INSERT INTO users (
            full_name, email, password_hash, phone, role, kyc_status,
            kyc_id_number, kyc_id_card_path, kyc_note, kyc_submitted_at, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        users,
    )

    owner_id = conn.execute(
        "SELECT id FROM users WHERE email = ?", ("owner@sharegear.co",)
    ).fetchone()[0]
    renter_id = conn.execute(
        "SELECT id FROM users WHERE email = ?", ("renter@sharegear.co",)
    ).fetchone()[0]
    pim_id = conn.execute(
        "SELECT id FROM users WHERE email = ?", ("pim@sharegear.co",)
    ).fetchone()[0]

    gear_items = [
        (
            owner_id,
            "เต็นท์โดม Nordisk Asgard 12.6 + ฟลายชีท",
            "camping",
            "เต็นท์แคมป์ปิ้งระดับพรีเมียม ผ้า Technical Cotton ระบายอากาศดีเยี่ยม นอนได้ 4-6 คน พร้อมกราวด์ชีทและเสาค้ำครบชุด",
            850,
            2500,
            "กรุงเทพฯ",
            "/assets/gear-tent.svg",
            json.dumps(["รองรับ 4-6 คน", "กันน้ำฝนระดับสูง", "แถมเสาและสมอบก"], ensure_ascii=False),
            4.9,
        ),
        (
            owner_id,
            "ชุดแคมป์ปิ้ง Eco Power Station 1000W + โคมไฟ",
            "camping",
            "แบตเตอรี่สำรองพกพา 1000Wh ชาร์จไฟได้ทั้งโน้ตบุ๊ก พัดลม และหม้อต้ม พร้อมโคมไฟ LED วินเทจปรับแสงได้ 3 ระดับ",
            650,
            2000,
            "เชียงใหม่",
            "/assets/gear-power.svg",
            json.dumps(["ความจุ 1000Wh", "พอร์ต AC 220V + USB-C", "น้ำหนักเบา 9.8 กก."], ensure_ascii=False),
            4.8,
        ),
        (
            owner_id,
            "Sony A7 IV + เลนส์ 24-70mm f/2.8 GM II",
            "camera",
            "ชุดกล้อง Mirrorless Full-Frame 33MP พร้อมเลนส์ซูมโปร G Master โฟกัสไว คมกริบ เหมาะทั้งงานถ่ายภาพและวิดีโอ 4K 60p",
            1450,
            5000,
            "กรุงเทพฯ",
            "/assets/gear-camera.svg",
            json.dumps(["Full-Frame 33MP", "4K 60p 10-bit", "แถมแบต 2 ก้อน + SD V90"], ensure_ascii=False),
            5.0,
        ),
        (
            owner_id,
            "เลนส์เทเลโปร Canon RF 70-200mm f/2.8L IS USM",
            "camera",
            "เลนส์เทเลโฟโต้ยอดนิยมสำหรับถ่ายคอนเสิร์ต กีฬา และพอร์ตเทรต ละลายหลังเนียนสวย พร้อมกันสั่น 5 สต็อป",
            900,
            3500,
            "ภูเก็ต",
            "/assets/gear-lens.svg",
            json.dumps(["รูรับแสง f/2.8 ตลอดช่วง", "กันสั่น 5 Stop", "มีฮูดและฟิลเตอร์ UV"], ensure_ascii=False),
            4.9,
        ),
        (
            owner_id,
            "สว่านโรตารี่ไร้สาย Bosch GBH 18V-26 + ดอกเจาะครบชุด",
            "tools",
            "เครื่องมือเจาะปูน-คอนกรีตกำลังสูง ระบบไร้สายคล่องตัว แถมแบตเตอรี่ ProCORE 18V 2 ก้อน และดอกสว่าน SDS-Plus 6 ขนาด",
            450,
            1500,
            "กรุงเทพฯ",
            "/assets/gear-drill.svg",
            json.dumps(["แรงกระแทก 2.6 จูล", "ระบบดูดฝุ่นเสริม", "แบต 18V 5.0Ah x 2"], ensure_ascii=False),
            4.8,
        ),
        (
            owner_id,
            "เลเซอร์วัดระดับ 16 เส้น 360 องศา + ขาตั้งอลูมิเนียม",
            "tools",
            "เครื่องวัดระดับเลเซอร์แสงสีเขียวคมชัดแม้กลางแจ้ง หมุนรอบทิศ 4D เหมาะกับงานปูกระเบื้อง ติดตั้งเฟอร์นิเจอร์และเดินระบบไฟ",
            320,
            1000,
            "ขอนแก่น",
            "/assets/gear-laser.svg",
            json.dumps(["แสงสีเขียว 16 เส้น", "ความแม่นยำ ±1mm/7m", "พร้อมรีโมทและขาตั้ง"], ensure_ascii=False),
            4.7,
        ),
        (
            owner_id,
            "ชุดราตรียาว Emerald Silk Evening Gown (Size S-M)",
            "fashion",
            "ชุดราตรีผ้าซิลค์ซาตินสีเขียวมรกต ดีไซน์เปิดไหล่หรูหรา คัตติ้งเนี๊ยบ ซักอบฆ่าเชื้อมาตรฐานพรีเมียมทุกครั้งหลังคืน",
            790,
            2000,
            "กรุงเทพฯ",
            "/assets/gear-gown.svg",
            json.dumps(["ไซส์ S-M (อก 32-35)", "ผ้าไหมซาตินนำเข้า", "ฟรีบริการปรับความยาวชั่วคราว"], ensure_ascii=False),
            4.9,
        ),
        (
            owner_id,
            "ชุดสูททักซิโด้ Midnight Tailored Tuxedo Set",
            "fashion",
            "สูททักซิโด้ทรงสลิมฟิตตัดเย็บเนี้ยบ พร้อมเสื้อเชิ้ต หูกระต่าย และพ็อกเก็ตสแควร์ เหมาะสำหรับงานแต่งงานและงานกาล่า",
            890,
            2500,
            "ชลบุรี",
            "/assets/gear-tuxedo.svg",
            json.dumps(["ไซส์ M-L (อก 38-41)", "ครบเซ็ต 4 ชิ้น", "ซักแห้งพร้อมใส่ทันที"], ensure_ascii=False),
            4.9,
        ),
    ]

    conn.executemany(
        """
        INSERT INTO gear_items (
            owner_id, title, category, description, daily_price, deposit_amount,
            location, image_url, specs_json, rating, is_active, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
        """,
        [(*item, now) for item in gear_items],
    )

    # Seed realistic bookings anchored to today so calendar immediately shows live busy dates
    d_pending_start = (today + timedelta(days=2)).isoformat()
    d_pending_end = (today + timedelta(days=4)).isoformat()  # 3 days on gear 3 (Sony A7 IV)

    d_confirmed_start = (today + timedelta(days=5)).isoformat()
    d_confirmed_end = (today + timedelta(days=6)).isoformat()  # 2 days on gear 1 (Tent)

    d_active_start = today.isoformat()
    d_active_end = (today + timedelta(days=1)).isoformat()  # 2 days on gear 5 (Bosch drill)

    d_completed_start = (today - timedelta(days=7)).isoformat()
    d_completed_end = (today - timedelta(days=5)).isoformat()  # 3 days on gear 7 (Gown)

    bookings = [
        (
            3,
            renter_id,
            d_pending_start,
            d_pending_end,
            3,
            1450,
            4350,
            5000,
            9350,
            "pending_payment",
            "/uploads/slips/demo_slip_01.svg",
            now,
            "ขอรับอุปกรณ์ที่จุดนัดรับสยาม เวลา 10:00 น.",
            now,
            now,
        ),
        (
            1,
            renter_id,
            d_confirmed_start,
            d_confirmed_end,
            2,
            850,
            1700,
            2500,
            4200,
            "confirmed",
            "/uploads/slips/demo_slip_01.svg",
            now,
            "ไปกางเต็นท์เขาใหญ่ครับ",
            now,
            now,
        ),
        (
            5,
            pim_id,
            d_active_start,
            d_active_end,
            2,
            450,
            900,
            1500,
            2400,
            "active",
            "/uploads/slips/demo_slip_01.svg",
            now,
            "ใช้เจาะผนังติดชั้นวางของคอนโด",
            now,
            now,
        ),
        (
            7,
            pim_id,
            d_completed_start,
            d_completed_end,
            3,
            790,
            2370,
            2000,
            4370,
            "completed",
            "/uploads/slips/demo_slip_01.svg",
            now,
            "งานเลี้ยงรุ่นเรียบร้อย ส่งคืนครบถ้วน",
            now,
            now,
        ),
    ]

    conn.executemany(
        """
        INSERT INTO bookings (
            gear_id, renter_id, start_date, end_date, days, daily_price,
            rental_total, deposit_amount, grand_total, status,
            payment_slip_path, payment_submitted_at, notes, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        bookings,
    )
