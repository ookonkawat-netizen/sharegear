# แชร์เกียร์ (SHAREGEAR)

> **"เปิดประสบการณ์ใหม่! ไม่ต้องซื้อ ก็ 'ใช้' ได้"**  
> **"ชีวิตง่ายกว่า กับการเข้าถึงอุปกรณ์คุณภาพ"**

เว็บแอปพลิเคชัน Full-Stack สำหรับแพลตฟอร์มเช่ายืมอุปกรณ์ 4 หมวดหมู่หลัก (อุปกรณ์แคมป์ปิ้ง, กล้อง & เลนส์, เครื่องมือช่างเฉพาะทาง, แฟชั่น & ชุดออกงาน) พัฒนาด้วย **Python Standard Library HTTP Server + SQLite3** และ **HTML5 / CSS3 / Vanilla JavaScript** (ไม่ต้องติดตั้งแพ็กเกจภายนอกเพิ่มเติม)

## วิธีรันแอปพลิเคชัน

```powershell
cd C:\Users\HP01\.gemini\antigravity\scratch\sharegear
python server.py
```

จากนั้นเปิดเบราว์เซอร์ไปที่ `http://127.0.0.1:8080`

## บัญชีทดสอบ (Demo Accounts)

| บทบาท | อีเมล | รหัสผ่าน | หมายเหตุ |
| :--- | :--- | :--- | :--- |
| ผู้ดูแลระบบ (Admin) | `admin@sharegear.co` | `admin123` | จัดการภาพรวม อนุมัติสลิป คืนมัดจำ และอนุมัติ KYC |
| ผู้ให้เช่า (Owner) | `owner@sharegear.co` | `owner123` | เพิ่ม/แก้ไข/ลบอุปกรณ์ และส่งมอบอุปกรณ์ |
| ผู้เช่า (Renter) | `renter@sharegear.co` | `renter123` | จองอุปกรณ์ อัปโหลดสลิป และยื่น KYC |
| สมาชิก (Pending KYC) | `pim@sharegear.co` | `pim1234` | มีเอกสารบัตรประชาชนรออนุมัติในหน้า Admin |

## การทดสอบระบบอัตโนมัติ (Automated Tests)

```powershell
python -m unittest discover -s tests -v
```

---
ผู้พัฒนา: นายกรกวรรษ เจตน์ดี ชั้น ม.5/12 เลขที่ 19
