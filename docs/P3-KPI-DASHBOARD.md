# Phase 3 — KPI & Dashboard (งานของ Mai: P3-KPI-01..04, P3-DSH-01..04, P3-EXE-01..03)

อ้างอิง: SRS v1.3 หัวข้อ 3.2, 8.15, 12.1–12.6 · PRD Phase 2–3 (นิยาม KPI, DSH-06, เกณฑ์ตรวจรับ, D-20/D-21/D-22)

## ภาพรวม

```
ticket, sla_clock, routing_event, ticket_tier_interval, ticket_status_history,
ticket_attachment, ticket_worklog, similarity_feedback, workload_weight
        │  routing-worker ทุก 5 นาที (หรือปุ่ม "รีเฟรชตอนนี้" ของ Admin)
        ▼
rpt_ticket_metrics (1 แถว/เคส)  +  rpt_ticket_event (เหตุการณ์ที่ใช้นับคะแนน/เปิดซ้ำ/SIM)
        │  SQL view ชื่อ rpt_*  (ไม่มีชื่อ เบอร์ อีเมลผู้ติดต่อ และไม่มีหัวข้อเคส)
        ▼
MariaDB user isms_report (SELECT เฉพาะ view rpt_*)  →  Metabase (self-host, JVM 1 GB)
        │  static embedding: backend ของ ISMS เซ็น JWT ทุกครั้ง, team_id ถูก lock
        ▼
หน้า /reports/executive และ /reports/team ใน ISMS
```

หลักการออกแบบ

1. **ตัวเลขชุดเดียว (D-22)** เวลา FRT/MTTR/SLA คิดด้วย `sla_engine.measurement()` ตัวเดียวกับการ์ด SLA ในหน้าเคส แล้วเก็บผลเป็นวินาทีในตารางสรุป view ทุกตัวอ่านจากตารางนี้ ตัวเลขจึงตรงกับหน้าเคสเสมอ
2. **ตัดเดือนในโค้ด ไม่ใช่ใน SQL** คอลัมน์ `reported_month`, `resolved_month`, ช่วงอายุงานค้าง และกลุ่มช่องทาง คำนวณใน Python ตอนรีเฟรช view จึงเป็น SQL มาตรฐาน (GROUP BY/SUM/CASE) ที่รันได้ทั้ง MariaDB และ SQLite ที่ใช้ในเทสต์ ทดสอบตัวเลขจาก view ตัวจริงได้
3. **view เก็บตัวตั้งและตัวหาร ไม่เก็บ %** เช่น `met_cases` กับ `evaluable_cases` Metabase รวมข้ามเดือน/ทีมแล้วค่อยหาร จึงไม่เกิดค่าเฉลี่ยของค่าเฉลี่ย
4. **รีเฟรชแบบเพิ่มส่วน** คำนวณใหม่เฉพาะเคสที่ยังเปิดอยู่ เคสที่ข้อมูลต้นทางเปลี่ยน (เทียบ `source_signature`) และทั้งหมดเมื่อแก้น้ำหนักคะแนน รองรับ 50,000 เคสโดยไม่ต้องคำนวณใหม่ทั้งก้อนทุก 5 นาที
5. **สิทธิ์คุมที่ ISMS ไม่พึ่ง Metabase (DSH-06, D-15)** ผู้ใช้ไม่เข้า Metabase ตรง ลิงก์ฝังเซ็นโดย backend อายุ 10 นาที หัวหน้าทีมได้ `team_id` ของตัวเองแบบ locked และทุก query ของแดชบอร์ดทีมบังคับ `team_id` (ไม่มีค่า = query ไม่รัน)

## ข้อมูลที่เพิ่ม (migration `p3kpi01_reporting`, ไม่แก้ migration เดิม)

| ตาราง / view | หน้าที่ |
|---|---|
| `workload_weight` | น้ำหนักคะแนน: S1=5, S2=3, S3=2, S4=1, รับงานส่งต่อ +1, สร้าง KB +1 (ADM-04) |
| `workload_weight_change` | ประวัติการแก้น้ำหนัก: ค่าเดิม ค่าใหม่ ใครแก้ เมื่อไร |
| `rpt_ticket_metrics` | ตารางสรุป 1 แถวต่อเคส (ไม่รวม DRAFT ในการนับ KPI แต่เก็บไว้ใช้นับเคสร่างค้าง) |
| `rpt_ticket_event` | เหตุการณ์: `resolved` (แก้เสร็จ), `resolve_credit` (คะแนนเจ้าของ), `handoff_in` (+1 ผู้รับ), `reopened`, `returned`, `sim_shown` |
| `rpt_refresh_state` | เวลารีเฟรชล่าสุด เวอร์ชันน้ำหนัก จำนวนเคสที่คำนวณ ระยะเวลา |
| `report_dashboard` | id ของ dashboard ใน Metabase ที่สคริปต์สร้าง (backend ใช้เซ็นลิงก์) |
| view `rpt_*` | ดูหัวข้อ "นิยาม KPI" ด้านล่าง |

## นิยาม KPI ที่ใช้คำนวณ (พจนานุกรม KPI)

เคสที่นับ (`is_counted`) = ไม่ใช่ DRAFT, DUPLICATE, CANCELLED · เดือนใช้เวลาไทย (Asia/Bangkok)

| KPI | view | วิธีคำนวณ | ช่วงเวลาอิง |
|---|---|---|---|
| 01 ปริมาณเคส | `rpt_kpi01_case_volume` | นับเคสที่นับได้ แยกช่องทาง ประเภท ผลิตภัณฑ์ ความรุนแรง | `reported_at` |
| 02 คะแนนภาระงาน | `rpt_kpi02_workload` | เจ้าของเคสได้น้ำหนักตามความรุนแรงเมื่อเคส RESOLVED/CLOSED (+1 ถ้ามี KB) และผู้รับได้ +1 ทุกครั้งที่ถูกส่งต่อเข้ามา (handoff, auto_escalate) | เวลาที่แก้เสร็จ / เวลาส่งต่อ |
| 03 FRT | `rpt_kpi03_first_response` | วินาทีทำการจาก `reported_at` ถึง `first_response_at` หักช่วงรอลูกค้า (S1 นับ 24×7) | `reported_at` |
| 04 MTTR | `rpt_kpi04_resolution_time` | วินาทีที่นาฬิกา SLA เดินจาก `reported_at` ถึง `resolved_at` หักช่วงรอลูกค้า | `resolved_at` |
| 05 อัตรา SLA | `rpt_kpi05_sla` | เคสที่ FRT และเวลาแก้อยู่ในเป้า ÷ เคสที่มีนโยบาย SLA และตัดสินได้แล้ว (แก้เสร็จ หรือเกิน SLA แล้ว) แยกเจ้าของและทีม | `reported_at` |
| 06 เปิดซ้ำ | `rpt_kpi06_reopen` | จำนวนครั้งที่เข้า REOPENED ÷ จำนวนครั้งที่แก้เสร็จในเดือนเดียวกัน นับให้เจ้าของเคส (BR-07) พร้อมจำนวนครั้งที่ถูกส่งกลับ (return) | เวลาเหตุการณ์ |
| 07 อัตราส่งต่อ | `rpt_kpi07_handoff` | เคสที่มี handoff/auto_escalate ≥ 1 ÷ เคสที่นับได้ และเวลาเฉลี่ยที่เคสอยู่ Tier 1 / Tier 0 | `reported_at` |
| 08 แก้จบที่จุดแรก | `rpt_kpi08_first_contact` | เคสที่แก้เสร็จโดยไม่เคยส่งต่อและไม่เคยรอลูกค้า ÷ เคสที่แก้เสร็จ | `resolved_at` |
| 09 ความครบถ้วน | `rpt_kpi09_completeness`, `rpt_kpi09_drafts` | เคสที่แก้เสร็จโดยมีลูกค้า ผลิตภัณฑ์ สาเหตุ วิธีแก้ครบ ÷ เคสที่แก้เสร็จ และเคสร่างค้างรายคน | `resolved_at` / ปัจจุบัน |
| 10 ใช้ความรู้ซ้ำ | `rpt_kpi10_knowledge_reuse` | การเลือก reuse หรือ link ÷ ครั้งที่ SIM แสดงผล (ค่าจริงหลัง Phase 5) | เวลาที่ SIM แสดงผล |
| 11 อายุงานค้าง | `rpt_kpi11_backlog_aging` | เคสที่ยังเปิดแยกช่วง 0–1, 2–3, 4–7, >7 วัน และจำนวนที่เกิน SLA แล้ว | ณ เวลารีเฟรช |
| 12 ปัญหาซ้ำซาก | `rpt_kpi12_recurring_problems` | ชั่วคราวจนกว่าจะมี Known Issue (Phase 5): เคสลูกของเคสร่มเดียวกัน ถ้าไม่มีเคสร่มใช้หมวดหมู่ปัญหา นับเคสและลูกค้าที่กระทบ | `reported_at` |
| 15 รายผลิตภัณฑ์ | `rpt_kpi15_product` | KPI-01 และ KPI-02 แยก ExamPlus, GetA, Logbook, บริการอื่น | `reported_at` / เวลาได้คะแนน |
| 16 ความครบของหลักฐาน | `rpt_kpi16_evidence` | เคสที่มีไฟล์แนบหรือบันทึกการสื่อสารกับลูกค้า ÷ เคสที่นับได้ | `reported_at` |
| 17 สัดส่วนช่องทาง | `rpt_kpi17_channel_mix` | KPI-01 แยก Portal / LINE OA / LINE ส่วนตัว / LINE Group / อื่น ๆ | `reported_at` |

view สำหรับตารางสดของหัวหน้าทีม: `rpt_live_queue` (ยังไม่มีผู้รับ + ใกล้ผิด SLA เรียงตามเวลาที่เหลือ) และ `rpt_live_waiting` (รอลูกค้า > 5 วัน, รอฝ่ายภายนอก > 14 วัน) · PRD-06: `rpt_prd06_customer_product` · view กลาง: `rpt_case_facts`

## แดชบอร์ด

**ผู้บริหาร (DSH-03)** ตัวกรอง: ตั้งแต่เดือน, ถึงเดือน, ผลิตภัณฑ์

1. ปริมาณเคสรายเดือนแยกผลิตภัณฑ์ + % เปลี่ยนจากเดือนก่อน + แยกช่องทาง/ประเภท (KPI-01, 15)
2. สัดส่วนความรุนแรงรายเดือน และจำนวน S1 (KPI-01)
3. ภาระงานรวมของทีมเป็นคะแนนถ่วงน้ำหนัก (KPI-02)
4. อัตรา SLA รายเดือนพร้อมเส้นเป้า (KPI-05)
5. 5 อันดับปัญหาซ้ำ พร้อมจำนวนเคสและลูกค้าที่กระทบ (KPI-12)
6. อายุงานค้าง และเคสที่เกิน SLA (KPI-11)
7. อัตราส่งต่อออกนอกทีม และเวลารอเฉลี่ยราย Tier (KPI-07)
8. สัดส่วนช่องทาง 100% รายเดือน (KPI-17)

**หัวหน้าทีม (DSH-04)** `team_id` locked + ตัวกรองเดือน

1. คิวยังไม่มีผู้รับ และเคสใกล้ผิด SLA (สด, ลิงก์เข้าเคส)
2. คะแนนภาระงานรายบุคคล (KPI-02)
3. รอลูกค้า > 5 วัน และรอฝ่ายภายนอก > 14 วัน (สด)
4. อัตราเปิดซ้ำ และเคสที่ถูกส่งกลับ (KPI-06)
5. ความครบถ้วนของข้อมูล และเคสร่างค้างรายคน (KPI-09)
6. FRT, MTTR, แก้จบที่จุดแรก (KPI-03, 04, 08)
7. ความครบของหลักฐาน (KPI-16)

**รายลูกค้าแยกผลิตภัณฑ์ (PRD-06, EXE-03)** ผู้บริหารเห็นทุกทีม หัวหน้าทีมเห็นเฉพาะทีมตัวเอง

## สิทธิ์ (SRS 3.2, BR-12, DSH-06)

| หน้า / API | Agent, Specialist, Developer | Team Lead | Executive | Admin |
|---|---|---|---|---|
| `/reports/executive` | 403 | 403 | ✓ ทุกทีม | ✓ |
| `/reports/team` | 403 | ✓ ทีมตัวเอง (locked) | ✓ เลือกทีม | ✓ เลือกทีม |
| `/reports/customers` | 403 | ✓ ทีมตัวเอง (locked) | ✓ | ✓ |
| ดูน้ำหนักคะแนน | — | อ่าน | อ่าน | อ่าน/แก้ |

## ลำดับการทำ

1. migration + model + view (KPI-01) → 2. ตัวรีเฟรช `rpt_ticket_metrics` + คะแนนภาระงาน (KPI-02, 03) → 3. pytest เทียบค่าที่คำนวณมือทุก KPI (KPI-04)
4. user `isms_report` + สิทธิ์ (DSH-01) → 5. Metabase ใน compose (DSH-02) → 6. endpoint ลิงก์ฝัง + หน้า `/reports` (DSH-03)
7. `scripts/metabase_setup.py` (DSH-04) → 8. แดชบอร์ดผู้บริหาร หัวหน้าทีม รายลูกค้า (EXE-01..03) → 9. ไล่เกณฑ์ตรวจรับ Phase 3

## วิธีรันบนเครื่อง

1. ใส่ค่าใน `.env` (ดูตัวอย่างใน `.env.example`): `ISMS_REPORT_DB_PASSWORD`, `METABASE_EMBED_SECRET` (`openssl rand -hex 32`), `METABASE_ADMIN_EMAIL`, `METABASE_ADMIN_PASSWORD`, `METABASE_SITE_URL`, `ISMS_SITE_URL`
2. สำรองฐานข้อมูล แล้วรัน migration: `python -m alembic upgrade head` (head = `p3kpi01_reporting`)
3. เปิด Metabase พร้อม stack เดิม: เพิ่ม `-f docker-compose.metabase.yml` ต่อท้ายคำสั่ง compose (พอร์ต `127.0.0.1:3200`, heap 1 GB, จำกัดหน่วยความจำ 2 GB)
4. สร้าง user อ่านอย่างเดียว: `scripts/report_db_user.sh` (รันซ้ำทุกครั้งที่มี view `rpt_*` ใหม่)
5. สร้างแดชบอร์ด: `python3 scripts/metabase_setup.py` (รันซ้ำได้ จะอัปเดตของเดิม ไม่สร้างซ้ำ) แก้การ์ดที่ `backend/app/jobs/metabase_setup.py` แล้วรันใหม่ ไม่แก้ใน Metabase โดยตรง
6. ตัวเลขสรุปใหม่ทุก 5 นาทีโดย routing-worker หรือ Admin กด "บันทึกและคำนวณใหม่" ในหน้าน้ำหนักคะแนน / `POST /api/v1/reports/refresh`

สำหรับ staging/prod ให้ตั้ง `COMPOSE_FILES="-f docker-compose.yml -f docker-compose.<env>.yml -f docker-compose.metabase.yml"` ก่อนรันสคริปต์ทั้งสอง และตั้ง `METABASE_SITE_URL` เป็นที่อยู่ที่เบราว์เซอร์ผู้ใช้เข้าถึงได้

**สมมติฐานที่ต้องยืนยันกับทีม:** SRS ไม่กำหนดตัวเลขเป้าอัตรา SLA จึงใช้เส้นเป้า 90% (เปลี่ยนได้ด้วย `METABASE_SLA_TARGET`) · KPI-10 และ KPI-12 เป็นค่าชั่วคราวจนกว่า SIM และ Known Issue (Phase 5) จะมีข้อมูลจริง

## ผลตรวจรับ (ทดสอบบนเครื่อง)

| เกณฑ์ | ผล |
|---|---|
| DSH-01 isms_report อ่านได้เฉพาะ view | `SELECT ticket` → ERROR 1142, `UPDATE rpt_live_queue` → ERROR 1142 |
| DSH-02 ทุก KPI ตรงค่าที่คำนวณมือ | `tests/test_reporting_kpi.py` 7 ข้อผ่าน (ชุดข้อมูล 9 เคส ครอบคลุมทุก view) |
| D-22 ตัวเลขตรงการ์ด SLA หน้าเคส | เทสต์เทียบ FRT/MTTR/breach กับ `GET /tickets/{id}` |
| DSH-03 ผู้บริหาร 8 การ์ด + ตัวกรองเดือน/ผลิตภัณฑ์ ≤ 3 วินาที | 8 การ์ดโหลดครบใน 0.2 วินาที |
| DSH-04 แก้ team_id ใน URL ไม่ได้ | API ล็อกทีมหัวหน้า · Metabase ตอบ "You can only specify a value for team_id in the JWT" · token ปลอม → "Message seems corrupt or manipulated" |
| DSH-06 agent1 เปิดรายงาน | 403 ทุกแดชบอร์ด, หัวหน้าทีมเปิดหน้าผู้บริหาร → 403 |
| ADM-04 เปลี่ยน S2 3→4 | เทสต์: คะแนนของเจ้าของเคส S2 เปลี่ยน 3→4 หลังรีเฟรช และมีประวัติการแก้ไข |
| G-06 เคสใหม่ขึ้นภายใน 5 นาที | routing-worker รีเฟรชทุกรอบ (5 นาที) เคสเปิดทุกเคสถูกคำนวณใหม่ทุกรอบ |
