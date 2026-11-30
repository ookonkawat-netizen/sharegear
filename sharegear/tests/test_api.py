"""Automated end-to-end API tests for SHAREGEAR."""

from __future__ import annotations

import base64
import json
import os
import sys
import tempfile
import threading
import unittest
from datetime import date, timedelta
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

os.environ["SHAREGEAR_QUIET"] = "1"

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from server import PUBLIC_DIR, create_server  # noqa: E402

SAMPLE_PNG_B64 = (
    "data:image/png;base64,"
    + base64.b64encode(
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
        b"\x00\x00\x03\x01\x01\x00\xc9\xfe\x92\xef\x00\x00\x00\x00IEND\xaeB`\x82"
    ).decode("ascii")
)


class ShareGearApiTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        tmp = Path(self.tmpdir.name)
        self.db_path = tmp / "test_sharegear.db"
        self.uploads_dir = tmp / "uploads"
        self.server = create_server(
            host="127.0.0.1",
            port=0,
            db_path=self.db_path,
            uploads_dir=self.uploads_dir,
            public_dir=PUBLIC_DIR,
        )
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.tmpdir.cleanup()

    def req(
        self,
        method: str,
        path: str,
        body: dict | None = None,
        token: str | None = None,
    ) -> tuple[int, dict]:
        url = f"http://127.0.0.1:{self.port}{path}"
        headers = {}
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if token:
            headers["Authorization"] = f"Bearer {token}"
        request = Request(url, data=data, headers=headers, method=method)
        try:
            with urlopen(request, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except HTTPError as err:
            return err.code, json.loads(err.read().decode("utf-8"))

    def login(self, email: str, password: str) -> tuple[str, dict]:
        status, res = self.req("POST", "/api/auth/login", {"email": email, "password": password})
        self.assertEqual(status, 200, res)
        return res["token"], res["user"]

    def test_seeded_catalog_and_static_homepage(self) -> None:
        with urlopen(f"http://127.0.0.1:{self.port}/", timeout=5) as resp:
            html = resp.read().decode("utf-8")
            self.assertEqual(resp.status, 200)
            self.assertIn("SHAREGEAR", html)
            self.assertIn("นายกรกวรรษ เจตน์ดี ชั้น ม.5/12 เลขที่ 19", html)

        status, res = self.req("GET", "/api/gear")
        self.assertEqual(status, 200)
        self.assertEqual(len(res["items"]), 8)

        status, cam = self.req("GET", "/api/gear?category=camera")
        self.assertEqual(status, 200)
        self.assertTrue(all(i["category"] == "camera" for i in cam["items"]))
        self.assertGreaterEqual(len(cam["items"]), 2)

    def test_auth_roles_and_kyc_approval(self) -> None:
        # Register new renter
        status, reg = self.req(
            "POST",
            "/api/auth/register",
            {
                "full_name": "ทดสอบ ผู้เช่าใหม่",
                "email": "newrenter@example.com",
                "password": "secret123",
                "phone": "0891112222",
                "role": "renter",
            },
        )
        self.assertEqual(status, 201, reg)
        renter_token = reg["token"]
        renter_id = reg["user"]["id"]

        # Renter cannot create gear or view admin overview
        st_gear, _ = self.req(
            "POST",
            "/api/gear",
            {"title": "Illegal Gear", "category": "camping", "daily_price": 100, "deposit_amount": 0},
            token=renter_token,
        )
        self.assertEqual(st_gear, 403)
        st_adm, _ = self.req("GET", "/api/admin/overview", token=renter_token)
        self.assertEqual(st_adm, 403)

        # Renter submits KYC with ID image
        st_kyc, kyc_res = self.req(
            "POST",
            "/api/kyc/submit",
            {
                "id_number": "1-1005-00223-44-5",
                "note": "ส่งบัตรประชาชนทดสอบ",
                "id_card_image": SAMPLE_PNG_B64,
            },
            token=renter_token,
        )
        self.assertEqual(st_kyc, 200, kyc_res)
        self.assertEqual(kyc_res["user"]["kyc_status"], "pending")
        self.assertTrue(kyc_res["user"]["kyc_id_card_path"].startswith("/uploads/kyc/"))

        # Admin approves KYC
        admin_token, _ = self.login("admin@sharegear.co", "admin123")
        st_app, app_res = self.req(
            "POST",
            f"/api/admin/kyc/{renter_id}",
            {"action": "approve", "note": "ผ่านการตรวจสอบ"},
            token=admin_token,
        )
        self.assertEqual(st_app, 200, app_res)
        self.assertEqual(app_res["user"]["kyc_status"], "approved")

    def test_owner_inventory_crud_and_smart_booking_lifecycle(self) -> None:
        owner_token, _ = self.login("owner@sharegear.co", "owner123")
        renter_token, _ = self.login("renter@sharegear.co", "renter123")
        admin_token, _ = self.login("admin@sharegear.co", "admin123")

        # Owner creates gear
        st, created = self.req(
            "POST",
            "/api/gear",
            {
                "title": "โดรน DJI Mini 4 Pro",
                "category": "camera",
                "daily_price": 1000,
                "deposit_amount": 3000,
                "location": "เชียงใหม่",
                "specs": ["4K HDR", "น้ำหนัก 249g"],
            },
            token=owner_token,
        )
        self.assertEqual(st, 201, created)
        gear_id = created["item"]["id"]

        # Owner updates gear
        st_up, updated = self.req(
            "PUT",
            f"/api/gear/{gear_id}",
            {
                "title": "โดรน DJI Mini 4 Pro Fly More",
                "category": "camera",
                "daily_price": 1200,
                "deposit_amount": 3500,
                "location": "เชียงใหม่",
            },
            token=owner_token,
        )
        self.assertEqual(st_up, 200, updated)
        self.assertEqual(updated["item"]["daily_price"], 1200)

        # Renter books days +10..+12 (3 days inclusive)
        d1 = (date.today() + timedelta(days=10)).isoformat()
        d2 = (date.today() + timedelta(days=12)).isoformat()
        st_bk, bk_res = self.req(
            "POST",
            "/api/bookings",
            {"gear_id": gear_id, "start_date": d1, "end_date": d2, "notes": "รับที่นิมมาน"},
            token=renter_token,
        )
        self.assertEqual(st_bk, 201, bk_res)
        booking = bk_res["booking"]
        self.assertEqual(booking["days"], 3)
        self.assertEqual(booking["rental_total"], 3600)
        self.assertEqual(booking["deposit_amount"], 3500)
        self.assertEqual(booking["grand_total"], 7100)
        self.assertEqual(booking["status"], "pending_payment")

        # Overlapping booking (+11..+13) must be rejected with 409 Conflict
        d_overlap_start = (date.today() + timedelta(days=11)).isoformat()
        d_overlap_end = (date.today() + timedelta(days=13)).isoformat()
        st_ov, _ = self.req(
            "POST",
            "/api/bookings",
            {"gear_id": gear_id, "start_date": d_overlap_start, "end_date": d_overlap_end},
            token=renter_token,
        )
        self.assertEqual(st_ov, 409)

        # Search by those overlapping dates should exclude gear_id
        st_search, search_res = self.req(
            "GET", f"/api/gear?start_date={d_overlap_start}&end_date={d_overlap_end}"
        )
        self.assertEqual(st_search, 200)
        self.assertFalse(any(i["id"] == gear_id for i in search_res["items"]))

        # Renter uploads payment slip
        st_slip, slip_res = self.req(
            "POST",
            f"/api/bookings/{booking['id']}/slip",
            {"slip_image": SAMPLE_PNG_B64},
            token=renter_token,
        )
        self.assertEqual(st_slip, 200, slip_res)
        self.assertTrue(slip_res["booking"]["payment_slip_path"].startswith("/uploads/slips/"))

        # Admin confirms booking
        st_conf, conf_res = self.req(
            "POST",
            f"/api/bookings/{booking['id']}/status",
            {"status": "confirmed"},
            token=admin_token,
        )
        self.assertEqual(st_conf, 200, conf_res)
        self.assertEqual(conf_res["booking"]["status"], "confirmed")

        # Owner cannot delete gear while booking is confirmed
        st_del_busy, _ = self.req("DELETE", f"/api/gear/{gear_id}", token=owner_token)
        self.assertEqual(st_del_busy, 409)

        # Owner marks active
        st_act, act_res = self.req(
            "POST",
            f"/api/bookings/{booking['id']}/status",
            {"status": "active"},
            token=owner_token,
        )
        self.assertEqual(st_act, 200, act_res)
        self.assertEqual(act_res["booking"]["status"], "active")

        # Admin marks completed (deposit refunded)
        st_comp, comp_res = self.req(
            "POST",
            f"/api/bookings/{booking['id']}/status",
            {"status": "completed"},
            token=admin_token,
        )
        self.assertEqual(st_comp, 200, comp_res)
        self.assertEqual(comp_res["booking"]["status"], "completed")

        # Now owner can delete gear cleanly
        st_del_ok, _ = self.req("DELETE", f"/api/gear/{gear_id}", token=owner_token)
        self.assertEqual(st_del_ok, 200)

        # Admin overview reflects bookings and revenue
        st_ovw, ovw = self.req("GET", "/api/admin/overview", token=admin_token)
        self.assertEqual(st_ovw, 200)
        self.assertGreaterEqual(ovw["total_bookings"], 5)
        self.assertGreater(ovw["total_revenue"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
