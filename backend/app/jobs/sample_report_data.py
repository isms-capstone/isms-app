"""Realistic sample cases for trying the Phase 3 dashboards locally (never staging/prod).

    docker compose ... exec app python -m app.jobs.sample_report_data          # add / replace
    docker compose ... exec app python -m app.jobs.sample_report_data --remove # take it out

Each case is played out the way it happens at the help desk: a customer reports a
problem on a channel, an agent picks it up and replies, may ask the customer for a
screenshot (PENDING_CUSTOMER), hand it to a specialist (Tier 1) or the developers
(Tier 0), the case is resolved, sometimes reopened, and closed a few days later.
Every step is written to the same tables the app writes (status history, SLA clock,
routing events, tier intervals, replies, attachments) with the time it happened, so
the SLA engine and the reporting refresh compute everything themselves. Steps after
"now" are not applied, which leaves recent cases open in a realistic state.

Sample rows are marked: tickets by legacy_case_no 'SAMPLE-…', customers by "(DEMO)",
extra staff by username 'sample_…'. Re-running removes the previous sample first.
"""
import random
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import select, text

import app.services.similarity  # noqa: F401  (registers the search_text listeners)
from app.api.v1.endpoints.tickets import next_ticket_number
from app.core.config import settings
from app.db.models.customer import Contact, Organization
from app.db.models.master_data import (
    CauseCode,
    Module,
    ProblemType,
    Product,
    ServiceStage,
    SolutionCode,
    Symptom,
    TicketType,
)
from app.db.models.product import ProductInstance
from app.db.models.routing import RoutingEvent, TierInterval
from app.db.models.sla import SlaClock
from app.db.models.ticket import Ticket
from app.db.models.ticket_attachment import TicketAttachment
from app.db.models.ticket_history import TicketStatusHistory
from app.db.models.user import Role, Team, User
from app.db.models.work_category import TicketWorklog
from app.db.session import SessionLocal
from app.services.reporting import refresh_reporting
from app.services.sla_engine import update_breach, utcnow

MARK = "SAMPLE-"
PRODUCT_NAMES = {"examplus": "ExamPlus", "geta": "GetA", "logbook": "Logbook"}
BKK = timedelta(hours=7)
START = datetime(2026, 7, 1)
rng = random.Random(2569)

# ----------------------------------------------------------------------------- people & customers
NEW_CUSTOMERS = [
    ("วิทยาลัยพยาบาลตัวอย่าง (DEMO)", ["logbook", "examplus"], ["อ.กมลวรรณ ฝ่ายวิชาการ", "คุณต้น งานทะเบียน"]),
    ("คณะทันตแพทยศาสตร์ตัวอย่าง (DEMO)", ["logbook", "geta"], ["ทพ.ภูมิ อาจารย์ประจำคลินิก", "คุณแพร งานการศึกษา"]),
    ("มหาวิทยาลัยตัวอย่างภาคเหนือ (DEMO)", ["examplus", "geta"], ["อ.ธนา ศูนย์ทดสอบ", "คุณเมย์ สำนักทะเบียน"]),
]
NEW_STAFF = [
    ("sample_agent3", "ปวีณา ซัพพอร์ต (Demo)", "Agent", "ทีมซัพพอร์ต", 2),
    ("sample_agent4", "ธีรภัทร ซัพพอร์ต (Demo)", "Agent", "ทีมซัพพอร์ต", 2),
    ("sample_specialist2", "วรากร ผู้เชี่ยวชาญ (Demo)", "Specialist", "ทีมผู้เชี่ยวชาญ", 1),
]

# ----------------------------------------------------------------------------- what customers report
# (product, module, problem, symptom, stage, type, severities, subject, description, path, cause, solution)
SCENARIOS = [
    ("examplus", "Student (Web)", "เข้าสอบไม่ได้", "บัญชีผู้ใช้/กลุ่ม", "ระหว่างสอบ", "Issues", "S2S2S1",
     "นักศึกษาเข้าห้องสอบไม่ได้ ขึ้นว่าไม่มีรายชื่อในการสอบ",
     "สอบวิชา {course} เริ่ม {hour}:00 นักศึกษา {n} คนเข้าห้องสอบไม่ได้ ระบบแจ้งว่าไม่มีรายชื่อ ตอนนี้ยังสอบไม่ได้ค่ะ",
     "fcr", "CFG", "ACCESS"),
    ("examplus", "Student (Web)", "ส่งคำตอบไม่สำเร็จ", "เครือข่าย/สภาพแวดล้อม", "ระหว่างสอบ", "Bugs", "S1S2",
     "กดส่งคำตอบแล้วหมุนค้าง คำตอบบางข้อไม่ถูกบันทึก",
     "ระหว่างสอบ {course} นักศึกษากดส่งคำตอบแล้วหน้าจอหมุนค้าง พอรีเฟรชคำตอบข้อหลัง ๆ หายไป มี {n} คนที่เจอ",
     "developer", "BUG", "PATCH"),
    ("examplus", "Student (App)", "แอปค้างระหว่างสอบ", "อุปกรณ์/แพลตฟอร์ม", "ระหว่างสอบ", "Issues", "S2S3",
     "แอปเด้งออกตอนเปิดข้อสอบบน iPad",
     "นักศึกษาใช้ iPad รุ่นเก่า เปิดข้อสอบแล้วแอปเด้งออก ลองติดตั้งใหม่แล้วก็ยังเป็น",
     "pending", "DEV", "WORKAROUND"),
    ("examplus", "Student (App)", "ดาวน์โหลดข้อสอบไม่ได้", "ดาวน์โหลด/อัปโหลดล้มเหลว", "ก่อนสอบ", "Issues", "S2S3",
     "ดาวน์โหลดชุดข้อสอบล่วงหน้าไม่ได้",
     "พรุ่งนี้มีสอบ {course} นักศึกษาดาวน์โหลดข้อสอบล่วงหน้าไม่ได้ ขึ้น error ค้างที่ 0%",
     "pending", "NET", "GUIDE"),
    ("examplus", "Teacher", "สร้าง/ตั้งค่าข้อสอบ", "ตั้งค่าไม่ถูกต้อง", "ก่อนสอบ", "Request", "S3S4",
     "ขอแก้เวลาเปิดสอบที่ตั้งไว้ผิด",
     "อาจารย์ตั้งเวลาเปิดสอบ {course} เป็น 13:00 แต่สอบจริง 09:00 แก้เองแล้วระบบไม่ยอมเพราะมีผู้เข้าสอบแล้ว",
     "fcr", "USR", "RECONFIG"),
    ("examplus", "Teacher", "ตรวจและประกาศคะแนน", "ข้อมูล/เนื้อหาผิด", "หลังสอบ", "Issues", "S3S2",
     "ประกาศคะแนนแล้วนักศึกษายังไม่เห็นคะแนน",
     "ประกาศคะแนน {course} ตั้งแต่เมื่อวาน แต่นักศึกษาส่วนหนึ่งยังไม่เห็นคะแนนของตัวเอง",
     "specialist", "CFG", "RECONFIG"),
    ("examplus", "Teacher", "จัดการกลุ่มผู้สอบ", "บัญชีผู้ใช้/กลุ่ม", "ก่อนสอบ", "Request", "S4S3",
     "ขอเพิ่มรายชื่อผู้สอบรอบซ่อม",
     "ขอเพิ่มรายชื่อนักศึกษาสอบซ่อม {course} จำนวน {n} คน แนบไฟล์รายชื่อมาให้แล้ว",
     "fcr", "USR", "GUIDE"),
    ("examplus", "Proctor", "ยืนยันตัวตนผู้สอบ", "อุปกรณ์/แพลตฟอร์ม", "ระหว่างสอบ", "Issues", "S2S1",
     "ผู้คุมสอบยืนยันตัวตนไม่ผ่าน กล้องไม่ขึ้นภาพ",
     "ห้องสอบ {room} ผู้คุมสอบสแกนหน้าผู้สอบไม่ผ่าน กล้องเป็นจอดำ ใช้ Chrome บน Windows",
     "specialist", "DEV", "WORKAROUND"),
    ("examplus", "Teacher", "ตรวจและประกาศคะแนน", "ดาวน์โหลด/อัปโหลดล้มเหลว", "หลังสอบ", "Export Data", "S4",
     "ขอไฟล์คะแนนรายข้อเป็น Excel",
     "รบกวนส่งออกคะแนนรายข้อของ {course} เป็น Excel เพื่อใช้วิเคราะห์ข้อสอบค่ะ",
     "fcr", "USR", "GUIDE"),
    ("geta", "Student", "มองไม่เห็นแบบประเมิน", "ตั้งค่าไม่ถูกต้อง", "ทั่วไป", "Issues", "S3",
     "นักศึกษามองไม่เห็นแบบประเมินรายวิชา",
     "เปิดแบบประเมิน {course} แล้ว แต่นักศึกษาชั้นปี {year} บอกว่าไม่เห็นในหน้าของตัวเอง",
     "fcr", "CFG", "RECONFIG"),
    ("geta", "Student", "ส่งงานไม่สำเร็จ", "ดาวน์โหลด/อัปโหลดล้มเหลว", "ทั่วไป", "Bugs", "S2S3",
     "แนบไฟล์ส่งงานแล้วขึ้น error 500",
     "นักศึกษาแนบไฟล์ PDF ขนาดประมาณ 15 MB แล้วกดส่ง ขึ้น error 500 ลองหลายเครื่องแล้ว",
     "developer", "BUG", "PATCH"),
    ("geta", "Admin", "นำเข้ารายชื่อ", "ข้อมูล/เนื้อหาผิด", "ทั่วไป", "Data Transfer", "S3",
     "นำเข้ารายชื่อนักศึกษาจากไฟล์ CSV ไม่ผ่าน",
     "นำเข้ารายชื่อภาคเรียนใหม่ ระบบแจ้งว่ารูปแบบไฟล์ไม่ถูกต้อง แต่ใช้ไฟล์แบบเดิมทุกเทอม",
     "pending", "DATA", "FIXDATA"),
    ("geta", "Admin", "สิทธิ์ผู้ใช้", "สิทธิ์การเข้าถึง", "ทั่วไป", "Request", "S3S4",
     "อาจารย์ใหม่ยังสร้างแบบประเมินไม่ได้",
     "อาจารย์ที่เพิ่งบรรจุ {n} ท่านยังไม่มีสิทธิ์สร้างแบบประเมิน รบกวนเพิ่มสิทธิ์ให้ด้วยครับ",
     "fcr", "CFG", "ACCESS"),
    ("geta", "Teacher", "ดูรายงานผล", "ข้อมูล/เนื้อหาผิด", "ทั่วไป", "Issues", "S3",
     "จำนวนผู้ตอบในรายงานไม่ตรงกับที่ตอบจริง",
     "รายงานผลประเมิน {course} บอกว่ามีผู้ตอบ {n} คน แต่ในรายชื่อมีคนตอบมากกว่านั้น",
     "specialist", "BUG", "FIXDATA"),
    ("logbook", "Clinical Procedures", "บันทึกหัตถการไม่สำเร็จ", "อุปกรณ์/แพลตฟอร์ม", "ทั่วไป", "Issues", "S2S3",
     "บันทึกหัตถการแล้วกดบันทึกไม่ได้",
     "นักศึกษาแพทย์ปี {year} กรอกหัตถการครบแล้วกดบันทึก ปุ่มไม่ตอบสนอง ใช้มือถือ Android",
     "pending", "DEV", "WORKAROUND"),
    ("logbook", "Clinical Procedures", "ข้อมูลหัตถการผิด", "ข้อมูล/เนื้อหาผิด", "ทั่วไป", "Data Recovery", "S2",
     "ข้อมูลหัตถการที่บันทึกไว้หายบางรายการ",
     "นักศึกษาแจ้งว่าหัตถการที่บันทึกช่วงเดือนก่อนหายไป {n} รายการ ใกล้ถึงกำหนดส่งแล้ว",
     "developer", "BUG", "FIXDATA"),
    ("logbook", "Supervisor Verification", "การแจ้งเตือนไม่ถึงอาจารย์", "ตั้งค่าไม่ถูกต้อง", "ทั่วไป", "Issues", "S3",
     "อาจารย์ไม่ได้รับอีเมลแจ้งให้รับรองหัตถการ",
     "อาจารย์ที่ปรึกษา {n} ท่านบอกว่าไม่ได้รับอีเมลแจ้งเตือนเลย นักศึกษาค้างรอรับรองหลายรายการ",
     "pending", "CFG", "RECONFIG"),
    ("logbook", "Supervisor Verification", "อาจารย์รับรองไม่ได้", "สิทธิ์การเข้าถึง", "ทั่วไป", "Issues", "S2S3",
     "อาจารย์กดรับรองแล้วสถานะไม่เปลี่ยน",
     "อาจารย์กดรับรองหัตถการของนักศึกษาแล้ว แต่สถานะยังเป็นรอรับรอง ลองหลายครั้งแล้ว",
     "specialist", "BUG", "PATCH"),
    ("logbook", "Portfolio", "ส่งออกแฟ้มสะสมงาน", "ดาวน์โหลด/อัปโหลดล้มเหลว", "ทั่วไป", "Issues", "S3S4",
     "ส่งออกแฟ้มสะสมงานเป็น PDF ไม่ได้",
     "กดส่งออก Portfolio เป็น PDF แล้วไฟล์ว่างเปล่า ต้องใช้ยื่นประกอบการประเมินสัปดาห์หน้า",
     "fcr", "USR", "GUIDE"),
    ("logbook", "Portfolio", "ส่งออกแฟ้มสะสมงาน", "แม่แบบ (Template)", "ทั่วไป", "Change Request", "S4",
     "ขอปรับแบบฟอร์มหัตถการสำหรับปีการศึกษาใหม่",
     "ปีการศึกษาหน้ามีหัตถการเพิ่ม {n} รายการ รบกวนปรับแบบฟอร์มให้ตรงกับหลักสูตรใหม่",
     "specialist", "CFG", "RECONFIG"),
]
COURSES = ["กายวิภาคศาสตร์ 1", "สรีรวิทยา", "เภสัชวิทยาพื้นฐาน", "ชีวเคมี", "จุลชีววิทยา", "การพยาบาลพื้นฐาน",
           "อายุรศาสตร์", "ศัลยศาสตร์", "สถิติเบื้องต้น", "ภาษาอังกฤษเพื่อวิชาชีพ"]
REPLIES = {
    "ack": ["รับเรื่องแล้วครับ กำลังตรวจสอบให้", "ได้รับแจ้งแล้วค่ะ ขอตรวจสอบสักครู่นะคะ",
            "รับทราบครับ กำลังเช็กการตั้งค่าของห้องสอบให้"],
    "ask": ["รบกวนส่งภาพหน้าจอที่ขึ้น error และรหัสนักศึกษา 1-2 คนมาให้ด้วยครับ",
            "ขอทราบรุ่นอุปกรณ์และเวอร์ชันแอปที่ใช้ด้วยค่ะ", "รบกวนแนบไฟล์ที่ใช้นำเข้ามาให้ตรวจสอบด้วยครับ"],
    "fixed": ["แก้ไขเรียบร้อยแล้วครับ รบกวนลองใหม่อีกครั้ง", "ปรับการตั้งค่าให้แล้วค่ะ ตอนนี้ใช้งานได้ตามปกติ",
              "ดำเนินการให้เรียบร้อยแล้วครับ หากยังพบปัญหาแจ้งกลับได้เลย"],
}
CHANNEL_SHIFT = {  # LINE ส่วนตัว falls and Portal grows month by month (the KPI-17 story)
    7: {"line_personal": 38, "line_oa": 22, "portal": 12, "phone": 18, "line_group": 6, "email": 4},
    8: {"line_personal": 33, "line_oa": 24, "portal": 16, "phone": 17, "line_group": 6, "email": 4},
    9: {"line_personal": 27, "line_oa": 26, "portal": 22, "phone": 15, "line_group": 6, "email": 4},
    10: {"line_personal": 21, "line_oa": 27, "portal": 29, "phone": 14, "line_group": 5, "email": 4},
    11: {"line_personal": 16, "line_oa": 27, "portal": 36, "phone": 13, "line_group": 5, "email": 3},
    12: {"line_personal": 11, "line_oa": 27, "portal": 43, "phone": 12, "line_group": 4, "email": 3},
}
MONTHLY_CASES = {7: 22, 8: 34, 9: 26, 10: 41, 11: 30, 12: 38}  # exam months (Aug, Oct, Dec) are busier
EXAM_MONTHS = {8, 10, 12}


@dataclass
class Plan:
    """One case: the customer's report, then the steps staff take, each with its time."""
    reported: datetime
    scenario: tuple
    severity: str
    channel: str
    organization: int
    contact: int | None
    instance: int
    steps: list = field(default_factory=list)
    extra: dict = field(default_factory=dict)


# ----------------------------------------------------------------------------- time helpers (UTC naive)
def bangkok(value):
    return value + BKK


def working(value, minutes):
    """Add working minutes (Mon–Fri 08:30–17:00 Bangkok), roughly like a real agent's day."""
    local = bangkok(value)
    left = minutes
    while left > 0:
        if local.weekday() >= 5 or local.hour >= 17:
            local = (local + timedelta(days=1)).replace(hour=8, minute=30)
            continue
        if local.hour < 8 or (local.hour == 8 and local.minute < 30):
            local = local.replace(hour=8, minute=30)
        end_of_day = local.replace(hour=17, minute=0)
        step = min(left, int((end_of_day - local).total_seconds() // 60))
        if step <= 0:
            local = (local + timedelta(days=1)).replace(hour=8, minute=30)
            continue
        local += timedelta(minutes=step)
        left -= step
    return local - BKK


def report_time(month, severity):
    day = rng.randint(1, 31 if month in (7, 8, 10, 12) else 30)
    try:
        local = datetime(2026, month, day, rng.choice([8, 9, 9, 10, 10, 11, 13, 14, 14, 15, 16]), rng.randint(0, 59))
    except ValueError:
        local = datetime(2026, month, 28, 10, 0)
    if severity != "S1" and local.weekday() >= 5:
        local += timedelta(days=7 - local.weekday())  # weekend reports land on Monday
    if severity == "S1" and rng.random() < 0.3:
        local = local.replace(hour=rng.choice([7, 18, 19, 20]))  # exams also run outside office hours
    return local - BKK


# ----------------------------------------------------------------------------- building the story
# How fast staff move per severity: S1 is handled within the hour, S4 can wait days.
FIRST_REPLY = {"S1": (3, 13), "S2": (5, 25), "S3": (15, 200), "S4": (30, 420)}  # minutes
PACE = {"S1": 0.12, "S2": 0.3, "S3": 1.0, "S4": 1.6}


def plan_case(month, lookups, staff, path=None):
    pool = lookups["scenarios"][month]
    scenario = rng.choice([s for s in pool if s[9] == path] if path else pool)
    severities = [scenario[6][i:i + 2] for i in range(0, len(scenario[6]), 2)]
    severity = rng.choice(severities)
    if month in EXAM_MONTHS and scenario[0] == "examplus" and severity == "S2" and rng.random() < 0.25:
        severity = "S1"
    org, instance, contact = rng.choice(lookups["instances"][scenario[0]])
    weights = CHANNEL_SHIFT[month]
    channel = rng.choices(list(weights), weights=list(weights.values()))[0]
    plan = Plan(report_time(month, severity), scenario, severity, channel, org, contact, instance)
    agent = rng.choice(staff["agents"])
    specialist = rng.choice(staff["specialists"])
    developer = staff["developer"]
    pace = PACE[severity] * (rng.uniform(2.5, 5) if rng.random() < 0.1 else 1)  # about 1 in 10 goes slowly

    def later(t, low, high, staff_time=True):
        minutes = rng.randint(low, high) * (pace if staff_time else 1)
        return t + timedelta(minutes=minutes) if severity == "S1" and staff_time else working(t, int(minutes) + 1)

    first = rng.randint(*FIRST_REPLY[severity]) * (rng.uniform(2, 4) if rng.random() < 0.1 else 1)
    t = plan.reported + timedelta(minutes=first) if severity == "S1" else working(plan.reported, int(first))
    plan.steps += [(t, "assign", agent), (t + timedelta(minutes=1), "reply", agent, rng.choice(REPLIES["ack"]))]
    t += timedelta(minutes=1)
    path = path or scenario[9]
    if rng.random() < 0.15 and path == "fcr":
        path = "pending"
    plan.extra["path"] = path
    if path == "pending":
        t = later(t, 15, 60)
        plan.steps += [(t, "status", "PENDING_CUSTOMER", agent), (t, "reply", agent, rng.choice(REPLIES["ask"]))]
        t = later(t, 60, 9 * 60 * (3 if rng.random() < 0.2 else 1), staff_time=False)  # the customer answers
        plan.steps += [(t, "attach", None, "screenshot.png"), (t, "status", "IN_PROGRESS", agent)]
    if path in ("specialist", "developer"):
        t = later(t, 20, 120)
        plan.steps.append((t, "handoff", agent, specialist, 2, 1))
        plan.steps.append((t, "note", specialist, "รับเรื่องต่อ กำลังตรวจสอบ log ของระบบ"))
        if path == "developer":
            t = later(t, 60, 6 * 60)
            plan.steps.append((t, "handoff", specialist, developer, 1, 0))
            plan.steps.append((t, "status", "PENDING_EXTERNAL", developer))
            t = later(t, 9 * 60, 8 * 9 * 60, staff_time=False)  # waiting for a fix release
            plan.steps.append((t, "status", "IN_PROGRESS", developer))
            plan.steps.append((t, "return", developer, specialist, 0, 1))
        elif rng.random() < 0.15:  # specialist sends it back: not enough information
            t = later(t, 30, 180)
            plan.steps.append((t, "return", specialist, agent, 1, 2))
            t = later(t, 60, 240)
            plan.steps.append((t, "handoff", agent, specialist, 2, 1))
        t = later(t, 60, 6 * 60)
        plan.steps.append((t, "return", specialist, agent, 1, 2))
    t = later(t, 20, 9 * 60)
    plan.steps += [(t, "reply", agent, rng.choice(REPLIES["fixed"])), (t, "resolve", agent)]
    if rng.random() < 0.08:  # the customer says it happens again
        t = later(t, 60, 9 * 60 * 2, staff_time=False)
        plan.steps.append((t, "status", "REOPENED", agent))
        t = later(t, 30, 240)
        plan.steps += [(t, "reply", agent, rng.choice(REPLIES["fixed"])), (t, "resolve", agent)]
    t = later(t, 9 * 60, 9 * 60 * 3, staff_time=False)  # closed after the customer confirms
    plan.steps.append((t, "close", agent))
    complete = rng.random() < (0.55 + 0.07 * (month - 7))  # data completeness improves over time
    plan.extra.update(complete=complete, attach=rng.random() < 0.3, agent=agent,
                      logged=0.35 + 0.08 * (month - 7))
    return plan


def apply(db, plan, lookups, now, index):
    (product, module, problem, symptom, stage, kind, _, subject, description, _, cause, solution) = plan.scenario
    filled = {"course": rng.choice(COURSES), "hour": rng.choice([9, 10, 13]), "n": rng.randint(2, 40),
              "room": f"{rng.choice('ABC')}{rng.randint(101, 305)}", "year": rng.randint(1, 6)}
    ticket = Ticket(
        ticket_no=next_ticket_number(db, plan.reported), subject=subject, description=description.format(**filled),
        status="NEW", ticket_type_id=lookups["types"][kind], channel=plan.channel,
        organization_id=plan.organization, contact_id=plan.contact, product_instance_id=plan.instance,
        module_id=lookups["modules"][(product, module)],
        category_id=lookups["problems"][(product, module, problem)],
        symptom_id=lookups["symptoms"].get((product, symptom)), service_stage_id=lookups["stages"].get((product, stage)),
        severity=plan.severity,
        impact_scope={"S1": "organization", "S2": "group"}.get(plan.severity, rng.choice(["single_user", "group"])),
        created_by_id=plan.extra["agent"].id,
        current_tier=2, reported_at=plan.reported, created_at=plan.reported, team_id=lookups["team"],
        legacy_case_no=f"{MARK}{index:04d}", reopen_count=0,
    )
    db.add(ticket)
    db.flush()
    status, since, tier_since = "NEW", plan.reported, plan.reported
    clocks = []

    def move(to, when, actor):
        nonlocal status, since
        db.add(TicketStatusHistory(ticket_id=ticket.id, from_status=status, to_status=to, actor_id=actor.id,
                                   created_at=when, details={}))
        clocks.append(SlaClock(ticket_id=ticket.id, status=status, started_at=since, ended_at=when))
        status, since = to, when

    def route(kind, source, target, from_tier, to_tier, when):
        nonlocal tier_since
        history = TicketStatusHistory(ticket_id=ticket.id, from_status=status, to_status=status, actor_id=source.id,
                                      created_at=when, details={"operation": kind})
        db.add(history)
        db.flush()
        reason = ("ต้องตรวจสอบการตั้งค่าเชิงลึก" if to_tier == 1 else "พบข้อผิดพลาดของระบบ ต้องให้ทีมพัฒนาแก้"
                  if to_tier == 0 else "ข้อมูลไม่พอ ขอให้สอบถามลูกค้าเพิ่ม" if kind == "return" and to_tier == 2
                  else "แก้ไขเสร็จ ส่งกลับให้แจ้งลูกค้า")
        db.add(RoutingEvent(ticket_id=ticket.id, status_history_id=history.id, actor_id=source.id, kind=kind,
                            from_user_id=source.id, to_user_id=target.id, from_tier=from_tier, to_tier=to_tier,
                            reason=reason, created_at=when))
        db.add(TierInterval(ticket_id=ticket.id, tier=from_tier, entered_at=tier_since, exited_at=when))
        tier_since = when
        ticket.current_tier, ticket.assignee_id = to_tier, target.id

    for step in sorted(plan.steps, key=lambda item: item[0]):
        when, action = step[0], step[1]
        if when > now:
            break
        if action == "assign":
            ticket.owner_id = ticket.assignee_id = step[2].id
        elif action == "reply":
            # Agents often answer in the LINE chat and forget to log it; logging improves month by month.
            if rng.random() < plan.extra["logged"]:
                db.add(TicketWorklog(ticket_id=ticket.id, is_internal=False, message=step[3], channel=plan.channel,
                                     author_id=step[2].id, created_at=when))
            if ticket.first_response_at is None:
                ticket.first_response_at = when
                move("IN_PROGRESS", when, step[2])
        elif action == "note":
            db.add(TicketWorklog(ticket_id=ticket.id, is_internal=True, message=step[3], channel="internal",
                                 author_id=step[2].id, created_at=when))
        elif action == "attach":
            db.add(TicketAttachment(ticket_id=ticket.id, original_name=step[3], stored_name=f"sample-{ticket.id}-{index}",
                                    content_type="image/png", size_bytes=184_000,
                                    uploaded_by_id=ticket.owner_id, created_at=when))
        elif action == "status":
            if step[2] == "REOPENED":
                ticket.reopen_count += 1
                ticket.resolved_at = None
            move(step[2], when, step[3])
        elif action in ("handoff", "return"):
            route(action, step[2], step[3], step[4], step[5], when)
        elif action == "resolve":
            move("RESOLVED", when, step[2])
            ticket.resolved_at = when
            ticket.assignee_id = ticket.owner_id
            if plan.extra["complete"]:
                ticket.root_cause_code_id = lookups["causes"][cause]
                ticket.resolution_code_id = lookups["solutions"][solution]
                ticket.resolution_detail = "ตรวจสอบและแก้ไขตามสาเหตุ แจ้งผลลูกค้าแล้ว"
        elif action == "close":
            move("CLOSED", when, step[2])
            ticket.closed_at = when
    clocks.append(SlaClock(ticket_id=ticket.id, status=status, started_at=since))
    db.add_all(clocks)
    db.add(TierInterval(ticket_id=ticket.id, tier=ticket.current_tier, entered_at=tier_since,
                        exited_at=since if status == "CLOSED" else None))
    if plan.extra["attach"] and ticket.owner_id:
        db.add(TicketAttachment(ticket_id=ticket.id, original_name="ภาพหน้าจอจากลูกค้า.jpg",
                                stored_name=f"sample-{ticket.id}-c", content_type="image/jpeg", size_bytes=240_000,
                                uploaded_by_id=ticket.owner_id, created_at=plan.reported))
    ticket.status = status
    db.flush()
    return ticket


def extras(db, lookups, staff, now, start_index):
    """Cases that are not ordinary: drafts, duplicates, cancellations, and fresh unassigned reports."""
    index = start_index
    made = []
    recent = now - timedelta(days=2)
    for hours in (1, 3, 5, 20, 26):  # new reports nobody has picked up yet
        plan = plan_case(12, lookups, staff)
        plan.reported, plan.steps = now - timedelta(hours=hours), []
        made.append(apply(db, plan, lookups, now, index))
        index += 1
    for _ in range(4):  # phone notes saved as drafts, still to be completed
        agent = rng.choice(staff["agents"])
        ticket = Ticket(ticket_no=None, subject="ลูกค้าโทรแจ้ง (บันทึกร่าง)", description="ยังไม่ได้กรอกรายละเอียด",
                        status="DRAFT", channel="phone", created_by_id=agent.id, reported_at=recent,
                        created_at=recent, current_tier=2, team_id=lookups["team"], legacy_case_no=f"{MARK}{index:04d}")
        db.add(ticket)
        index += 1
    db.flush()
    originals = made[:2]
    for original in originals:  # the same problem reported twice by two people
        duplicate = Ticket(ticket_no=next_ticket_number(db, original.reported_at), subject=original.subject,
                           description=original.description, status="DUPLICATE", channel="line_group",
                           organization_id=original.organization_id, product_instance_id=original.product_instance_id,
                           severity=original.severity, created_by_id=original.created_by_id,
                           reported_at=original.reported_at + timedelta(minutes=12),
                           created_at=original.reported_at + timedelta(minutes=12), current_tier=2,
                           master_ticket_id=original.id, team_id=lookups["team"], legacy_case_no=f"{MARK}{index:04d}")
        db.add(duplicate)
        index += 1
    # Work in flight right now: cut each story at a given step so the case stays open there.
    in_flight = [("pending", "PENDING_CUSTOMER", 2), ("pending", "PENDING_CUSTOMER", 7),
                 ("pending", "PENDING_CUSTOMER", 9), ("developer", "PENDING_EXTERNAL", 17),
                 ("developer", "PENDING_EXTERNAL", 6), ("specialist", "handoff", 1), ("specialist", "handoff", 0),
                 ("fcr", "reply", 0), ("fcr", "reply", 0), ("pending", "reply", 1)]
    for path, stop, days in in_flight:
        plan = plan_case(12, lookups, staff, path=path)
        shift = (now - timedelta(days=days, hours=rng.randint(2, 6))) - plan.reported
        plan.reported += shift
        plan.steps = [(when + shift, *rest) for when, *rest in plan.steps]
        cut = next(when for when, action, *rest in plan.steps
                   if action == stop or (action == "status" and rest[0] == stop))
        plan.steps = [step for step in plan.steps if step[0] <= cut]
        made.append(apply(db, plan, lookups, now, index))
        index += 1
    for month in (9, 11):
        plan = plan_case(month, lookups, staff)
        plan.steps = plan.steps[:2]  # picked up and answered, then the customer withdrew it
        ticket = apply(db, plan, lookups, now, index)
        index += 1
        ticket.status, ticket.cancel_reason = "CANCELLED", "ลูกค้าแจ้งว่าแก้เองได้แล้ว"
        ticket.resolved_at = ticket.closed_at = None
    return made


# ----------------------------------------------------------------------------- setup & cleanup
def remove(db):
    ids = [row[0] for row in db.execute(select(Ticket.id).where(Ticket.legacy_case_no.like(f"{MARK}%")))]
    if not ids:
        return 0
    references = db.execute(text(
        "SELECT table_name, column_name FROM information_schema.key_column_usage "
        "WHERE table_schema = DATABASE() AND referenced_table_name = 'ticket' AND table_name <> 'ticket'")).all()
    params = {"ids": ids}
    in_ids = "(" + ",".join(str(value) for value in ids) + ")"
    # routing_event points at ticket_status_history, so it must go first.
    order = sorted(references, key=lambda ref: 0 if ref[0] == "routing_event" else 1)
    for table, column in order:
        db.execute(text(f"DELETE FROM `{table}` WHERE `{column}` IN {in_ids}"), params)
    db.execute(text(f"UPDATE ticket SET master_ticket_id = NULL WHERE master_ticket_id IN {in_ids}"))
    db.execute(text(f"DELETE FROM ticket WHERE id IN {in_ids}"))
    db.execute(text(f"DELETE FROM rpt_ticket_metrics WHERE ticket_id IN {in_ids}"))
    db.execute(text(f"DELETE FROM rpt_ticket_event WHERE ticket_id IN {in_ids}"))
    db.commit()
    return len(ids)


def ensure_reference(db):
    roles = {role.name: role.id for role in db.scalars(select(Role))}
    teams = {team.name: team.id for team in db.scalars(select(Team))}
    template = db.scalar(select(User).where(User.username == "agent1"))
    for username, name, role, team, tier in NEW_STAFF:
        if not db.scalar(select(User).where(User.username == username)):
            db.add(User(username=username, email=f"{username}@isms.local", full_name=name, is_active=True,
                        hashed_password=template.hashed_password, role_id=roles[role], team_id=teams[team],
                        default_tier=tier))
    products = {product.code: product.id for product in db.scalars(select(Product))}
    for name, codes, contacts in NEW_CUSTOMERS:
        org = db.scalar(select(Organization).where(Organization.name == name))
        if org is None:
            org = Organization(name=name, is_active=True)
            db.add(org)
            db.flush()
            for contact in contacts:
                db.add(Contact(organization_id=org.id, name=contact, is_active=True))
            for code in codes:
                db.add(ProductInstance(organization_id=org.id, product_id=products[code], code=f"{code}-{org.id}",
                                       name=f"{PRODUCT_NAMES[code]} · "
                                            f"{name.replace(' (DEMO)', '')}",
                                       version="2026.2", environment="production", url="https://example.invalid"))
    db.commit()


def load(db):
    products = {product.id: product.code for product in db.scalars(select(Product))}
    modules = {(products[m.product_id], m.name): m.id for m in db.scalars(select(Module)) if m.product_id in products}
    module_product = {m.id: products.get(m.product_id) for m in db.scalars(select(Module))}
    module_name = {m.id: m.name for m in db.scalars(select(Module))}
    lookups = {
        "types": {row.name: row.id for row in db.scalars(select(TicketType))},
        "modules": modules,
        "problems": {(module_product[p.module_id], module_name[p.module_id], p.name): p.id
                     for p in db.scalars(select(ProblemType))},
        "symptoms": {(products.get(s.product_id), s.name): s.id for s in db.scalars(select(Symptom))},
        "stages": {(products.get(s.product_id), s.name): s.id for s in db.scalars(select(ServiceStage))},
        "causes": {row.code: row.id for row in db.scalars(select(CauseCode))},
        "solutions": {row.code: row.id for row in db.scalars(select(SolutionCode))},
        "team": db.scalar(select(Team.id).where(Team.name == "ทีมซัพพอร์ต")),
    }
    contacts = {}
    for contact in db.scalars(select(Contact).where(Contact.is_active.is_(True), Contact.name != "name")):
        contacts.setdefault(contact.organization_id, []).append(contact.id)
    instances = {}
    for row in db.scalars(select(ProductInstance)):
        code = products.get(row.product_id)
        if code in ("examplus", "geta", "logbook"):
            instances.setdefault(code, []).append(
                (row.organization_id, row.id, rng.choice(contacts.get(row.organization_id, [None]))))
    lookups["instances"] = instances
    available = {code for code in instances}
    lookups["scenarios"] = {}
    for month in MONTHLY_CASES:
        pool = [s for s in SCENARIOS if s[0] in available]
        if month in EXAM_MONTHS:  # exam months: more ExamPlus trouble
            pool += [s for s in pool if s[0] == "examplus"]
        lookups["scenarios"][month] = pool
    staff = {
        "agents": list(db.scalars(select(User).where(User.username.in_(
            ["agent1", "agent2", "sample_agent3", "sample_agent4"])))),
        "specialists": list(db.scalars(select(User).where(User.username.in_(["specialist", "sample_specialist2"])))),
        "developer": db.scalar(select(User).where(User.username == "developer")),
    }
    return lookups, staff


def main():
    if not settings.is_local:
        sys.exit("sample_report_data: local environment only")
    with SessionLocal() as db:
        removed = remove(db)
        if "--remove" in sys.argv:
            refresh_reporting(db, full=True)
            db.commit()
            print(f"removed {removed} sample cases")
            return
        ensure_reference(db)
        lookups, staff = load(db)
        now = utcnow()
        plans = [plan_case(month, lookups, staff) for month, count in MONTHLY_CASES.items() for _ in range(count)]
        plans = [plan for plan in plans if plan.reported < now - timedelta(hours=6)]
        plans.sort(key=lambda plan: plan.reported)
        tickets = [apply(db, plan, lookups, now, index) for index, plan in enumerate(plans, start=1)]
        tickets += extras(db, lookups, staff, now, len(plans) + 1)
        db.commit()
        for ticket in tickets:  # the SLA engine decides breaches and due times, as the worker does
            update_breach(db, ticket, now)
        db.commit()
        result = refresh_reporting(db, full=True)
        db.commit()
        print(f"removed {removed}, added {len(tickets)} cases + drafts/duplicates/cancelled; "
              f"refreshed {result.get('tickets_refreshed')}")


if __name__ == "__main__":
    main()
