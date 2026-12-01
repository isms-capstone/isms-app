# Portal รวม: อีเมล → Magic Link → Product ตามสิทธิ์

Branch: `feature/portal_update` (แก้ใน repo เดิม `C:/Users/MuNe/ISMS/isms-app`).

## Flow ปัจจุบัน

1. เปิด `/portal/login` กรอกอีเมล ไม่ต้องเลือก Product หรือกรอกรหัสผ่าน
2. หากเชื่อม API แล้ว ISMS ค้นอีเมลกับ Product ต้นทางด้วย App ID/Secret ฝั่งเซิร์ฟเวอร์
3. ส่ง Magic Link ไปยังอีเมลที่ต้นทางยืนยันว่าตรงกับอีเมลที่ขอเข้า
4. กดลิงก์และยืนยัน เข้า Portal รวม `/portal`
5. Product เดียว: เลือกอัตโนมัติ หลาย Product: แสดงเคสรวมตามสิทธิ์ (พักปุ่มเลือก Product ตามคำขอล่าสุด)
6. ฟอร์มแจ้งปัญหาเลือกได้เฉพาะระบบที่มีสิทธิ์ ดูเคสตามสิทธิ์ own/organization เดิม

อีเมลเดียวในหลายองค์กรจะได้รับลิงก์แยกตามองค์กร (และผู้ติดต่อหาก mapping เดิมแยกกัน)
ไม่รวมองค์กรหรือบัญชีเข้าด้วยกันอัตโนมัติ ชื่อ Product จะไม่ถูกเปิดเผยก่อนยืนยันอีเมล
ลิงก์ Product เก่าไม่ใช้เป็นหลักฐานสิทธิ์ หน้า Login เป็นหน้ารวมเดียวกัน

## สถานะการเชื่อมต่อ

ยังไม่มี API จริงหรือ App ID/Secret จากทีม Product ทดสอบตัวเชื่อมด้วย HTTP mocks
เท่านั้น เมื่อไม่ตั้งค่า `PORTAL_DIRECTORIES` จะใช้ผู้ติดต่อ อีเมล และระบบที่องค์กร
ลงทะเบียนไว้ใน ISMS เดิมแทน จึงลอง Flow รวมในเครื่องได้ก่อน
การเปลี่ยนรหัสผ่านของ Product ไม่กระทบ เพราะ ISMS ไม่รับหรือเก็บรหัสผ่าน Product

## Proposed API contract (must agree with Product teams)

Set server-only `PORTAL_DIRECTORIES` JSON. The following is an ISMS proposal,
not a claim that GETA/GetX/Logbook already implement this API:

```json
{
  "geta": {
    "name": "GETA",
    "product_id": 2,
    "lookup_url": "https://directory.example.org/isms/lookup",
    "app_id": "replace-with-issued-id",
    "app_secret": "replace-with-issued-secret",
    "organization_map": {"source-school-42": 7}
  }
}
```

Replace example IDs with existing local Product/organization IDs. API uses POST
with `X-App-ID`, `X-App-Secret` and `{"login":"customer@example.org"}`. It must
support **email lookup**, return one unambiguous membership, and use 404 for absent
accounts. Multiple projects per Product require an explicit future contract,
not silently picking an organization. Expected 200 JSON:

```json
{"subject":"stable-user-id","organization_id":"source-school-42","name":"Customer","email":"customer@example.org","active":true}
```

`active` must mean entitlement to this Product. Stable IDs must not be reassigned.
The registered returned email must equal the requested email; browser-supplied
organization IDs, passwords, source URLs and cookie sharing are never trusted.
Configured endpoints use HTTPS only, never follow redirects with credentials,
and have a five-second timeout. Up to eight configured source lookups run in
parallel; database work stays on one thread. A source outage fails closed with
503 and queues no partial login, rather than falling back to local registry data.
No App Secret, customer list or directory token is returned to unauthenticated
callers. There is no directory cache in this version.

## Session and permission checks

New emailed links store all verified Product/source identities for a single
contact and organization. Only a hash of the one-time token is stored in its
lookup column. Session cookies reference that row rather than embedding all
memberships, keeping cookies small. Each authenticated request and redemption
rechecks the saved source identities, registered email and Product eligibility.
A disabled/reassigned account, changed email or revoked membership invalidates
that session; request a new link to obtain current permissions.

Case list/detail/create enforce the authorized Product set and own/organization
visibility server-side. A UI Product filter never grants access. Legacy signed
Product SSO entry remains supported with a Product-scoped session.
With no configured directories the existing registered-contact login remains;
when configured, old unscoped registry sessions/links cannot bypass source checks.

Request throttling: three attempts per normalized email per minute and 120 total
per minute, shared in the database. Successful link resend delay: 60 seconds.
Magic Links expire in 15 minutes, work once, and are redeemed only by explicit
POST confirmation (mail scanner GET does not consume them). Production needs
working SMTP and the mail worker. Local registry-only mode without SMTP exposes
its existing development link; configured source mode never exposes links.

## Deployment

Rebuild backend/frontend and the shared worker image, then apply
`python -m alembic upgrade head` before starting the application.
New revision `por04_email_portal` adds one nullable JSON column on
`portal_magic_link`, following `por03_product_directory`. It does not replace
customer data. Set the public `PORTAL_BASE_URL`, HTTPS and `POR_SMTP_*` for real mail.
Consumed-link retention is at least the configured session duration plus one hour (minimum one day).
Do not commit real `.env` files or App Secrets.

## วิธีทดสอบ Manual

1. เพิ่มอีเมลของคุณให้ผู้ติดต่อที่ใช้งานอยู่ขององค์กรที่มีระบบลงทะเบียนแล้ว
2. เปิด `/portal/login` กรอกอีเมลและกดส่งลิงก์ ในโหมดพัฒนาไม่มี SMTP ให้กดลิงก์ที่แสดง
3. กดยืนยัน ดูว่าชื่อองค์กรและเคสเป็นของผู้ติดต่อนี้ ไม่เห็นเคสของคนอื่นเมื่อสิทธิ์เป็น own
4. องค์กรมี Product เดียว: ชื่อ Product ขึ้นอัตโนมัติ ไม่ต้องเลือกก่อน Login
5. หลาย Product: แสดงเคสรวมตามสิทธิ์ ไม่มีปุ่มเลือก Product; ตัวกรองสถานะยังทำงาน
6. เปิดฟอร์มแจ้งปัญหา: ต้องเลือกได้เฉพาะระบบในสิทธิ์ขององค์กร/บัญชีนี้
7. ลอง URL เคสองค์กรอื่นหรือ Product ที่ไม่ได้รับสิทธิ์: ต้องดูไม่ได้
8. ใช้ลิงก์เดิมซ้ำหรือรอเกิน 15 นาที: ต้องถูกปฏิเสธ
9. หน้า สถานะระบบ ต้องกดกลับหน้า Login ได้โดยไม่วน ไม่มีการบังคับ Login เพื่อดูประกาศสาธารณะ
10. เมื่อ API จริงพร้อม: ทดสอบอีเมลเดียวหลาย Product, อีเมลไม่ตรงต้นทาง,
    ยกเลิกสิทธิ์, เปลี่ยนอีเมล, API ล่ม และอีเมลเดียวหลายองค์กร ต้องแยกขอบเขตถูกต้อง

## Checks and limits

Backend tests exercise source HTTP mocks and SQLite fixtures; these are not live
Product integration or proof of actual SMTP delivery. Migration tests cover
upgrade/downgrade while retaining existing links. Frontend tests cover shared
email login, one/multiple Products after login, filters and public navigation.
Previous dependency installation reported existing frontend audit findings
(9 moderate / 1 critical); this branch does not update those dependencies.
