"""Summary cards above each dashboard (DSH-03/04): "right now" and "this month vs last month".

Numbers come from the same rpt_* views the Metabase charts read (D-22), so a card and
the chart under it always agree. The page shows these as plain cards because a stat
like "+400% MoM" is hard to read; the page writes "last month 9 (+22)" instead.
"""
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import text

from app.jobs.metabase_cards import SLA_TARGET

BANGKOK = ZoneInfo("Asia/Bangkok")
THAI_MONTHS = ["ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.", "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."]


def thai_month(month):
    year, number = (int(part) for part in month.split("-"))
    return f"{THAI_MONTHS[number - 1]} {year + 543}"


def previous_month(month):
    year, number = (int(part) for part in month.split("-"))
    return f"{year - 1}-12" if number == 1 else f"{year}-{number - 1:02d}"


def current_month(now=None):
    return (now or datetime.now(BANGKOK)).astimezone(BANGKOK).strftime("%Y-%m")


def month_list(first, now=None):
    """'YYYY-MM' from the first month with data to this month, newest first, with Thai labels."""
    last = current_month(now)
    months, month = [], last
    while month >= first:
        months.append({"value": month, "label": thai_month(month)})
        month = previous_month(month)
    return months


class _Query:
    def __init__(self, db, team_id, product):
        self.db, self.team_id, self.product = db, team_id, product

    def where(self, month=None, *, team=True, product=True):
        clause, params = "1 = 1", {}
        if team and self.team_id:
            clause += " AND team_id = :team"
            params["team"] = self.team_id
        if product and self.product:
            clause += " AND product_group = :product"
            params["product"] = self.product
        if month:
            clause += " AND month = :month"
            params["month"] = month
        return clause, params

    def one(self, sql, **kwargs):
        clause, params = self.where(**kwargs)
        value = self.db.execute(text(sql.format(where=clause)), params).scalar()
        return float(value) if value is not None else None

    def ratio(self, view, numerator, denominator, month, scale=1.0):
        clause, params = self.where(month)
        row = self.db.execute(text(f"SELECT SUM({numerator}), SUM({denominator}) FROM {view} WHERE {clause}"),
                              params).one()
        if not row[1]:
            return None
        return float(row[0] or 0) / float(row[1]) * scale


def tile(key, label, value, unit, hint, previous=None, better=None, alert=False):
    """better: 'up' or 'down' says which way is good; None for counts that are neither."""
    return {"key": key, "label": label, "value": value, "unit": unit, "hint": hint,
            "previous": previous, "better": better, "alert": alert and bool(value),
            "target": SLA_TARGET if key == "sla" else None}


def _monthly(q, month, keys):
    before = previous_month(month)
    found = {
        "cases": lambda m: q.one("SELECT SUM(cases) FROM rpt_kpi01_case_volume WHERE {where}", month=m),
        "sla": lambda m: q.ratio("rpt_kpi05_sla", "met_cases", "evaluable_cases", m),
        "fcr": lambda m: q.ratio("rpt_kpi08_first_contact", "fcr_cases", "resolved_cases", m),
        "handoff": lambda m: q.ratio("rpt_kpi07_handoff", "handed_off_cases", "cases", m),
        "frt": lambda m: q.ratio("rpt_kpi03_first_response", "frt_seconds_total", "responded_cases", m, 1 / 60),
        "mttr": lambda m: q.ratio("rpt_kpi04_resolution_time", "resolution_seconds_total", "resolved_cases", m,
                                  1 / 3600),
        "reopen": lambda m: q.ratio("rpt_kpi06_reopen", "reopened_count", "resolved_count", m),
        "complete": lambda m: q.ratio("rpt_kpi09_completeness", "complete_cases", "resolved_cases", m),
        "evidence": lambda m: q.ratio("rpt_kpi16_evidence", "evidence_cases", "cases", m),
    }
    meta = {
        "cases": ("เคสใหม่", "cases", None, "KPI-01 เคสที่แจ้งเข้ามาในเดือน ไม่นับร่าง เคสซ้ำ และเคสที่ยกเลิก"),
        "sla": ("ปิดทันเวลา SLA", "percent", "up", "KPI-05 เคสที่ตอบและแก้ทันเวลา ÷ เคสที่ปิดแล้วหรือเลยเวลาแล้ว"),
        "fcr": ("แก้จบในครั้งแรก", "percent", "up", "KPI-08 เคสที่แก้เสร็จโดยไม่ต้องส่งต่อและไม่ต้องรอลูกค้า"),
        "handoff": ("ต้องส่งต่อ Tier 1/0", "percent", "down", "KPI-07 เคสที่ส่งให้ผู้เชี่ยวชาญหรือทีมพัฒนาอย่างน้อยครั้งหนึ่ง"),
        "frt": ("ตอบครั้งแรกเฉลี่ย", "minutes", "down", "KPI-03 นับเฉพาะเวลาทำการ (S1 นับตลอด 24 ชม.)"),
        "mttr": ("แก้เสร็จเฉลี่ย", "hours", "down", "KPI-04 เวลาที่นาฬิกา SLA เดิน ไม่นับช่วงรอลูกค้า"),
        "reopen": ("ถูกเปิดซ้ำ", "percent", "down", "KPI-06 ครั้งที่ลูกค้าแจ้งว่ายังไม่หาย ÷ ครั้งที่แก้เสร็จ"),
        "complete": ("ปิดเคสข้อมูลครบ", "percent", "up", "KPI-09 มีลูกค้า ผลิตภัณฑ์ สาเหตุ และวิธีแก้ครบ"),
        "evidence": ("มีหลักฐานแนบ", "percent", "up", "KPI-16 มีไฟล์แนบหรือบันทึกการตอบลูกค้า"),
    }
    tiles = []
    for key in keys:
        label, unit, better, hint = meta[key]
        tiles.append(tile(key, label, found[key](month), unit, hint, found[key](before), better))
    return tiles


def _live(q, keys):
    metrics = "SELECT COUNT(*) FROM rpt_ticket_metrics WHERE is_counted = 1 AND is_open = 1 AND {where}"
    found = {
        "open": ("เคสที่ยังเปิดอยู่", metrics, "ทุกเคสที่ยังไม่ได้แก้เสร็จ", False),
        "overdue": ("เกิน SLA แล้ว", metrics + " AND sla_breached = 1", "เลยเวลาตอบหรือเวลาแก้ที่สัญญาไว้", True),
        "at_risk": ("ใกล้เกิน SLA", metrics + " AND sla_breached = 0 AND sla_at_risk = 1",
                    "ใช้เวลาไปแล้วเกิน 75% ของเวลาที่สัญญาไว้", True),
        "s1": ("S1 วิกฤตที่ยังเปิด", metrics + " AND severity = 'S1'", "ระบบใช้งานไม่ได้ทั้งหน่วยงาน", True),
        "unassigned": ("ยังไม่มีคนรับ", metrics + " AND assignee_id IS NULL", "เคสในคิวที่ยังไม่มีผู้รับผิดชอบ", True),
        "waiting": ("รอลูกค้า/ทีมอื่นนาน", "SELECT COUNT(*) FROM rpt_live_waiting WHERE {where}",
                    "รอลูกค้าเกิน 5 วัน หรือรอทีมอื่นเกิน 14 วัน · กดดูเคสที่รอทั้งหมด", True),
        "drafts": ("ร่างที่ยังไม่กรอกต่อ", "SELECT SUM(drafts) FROM rpt_kpi09_drafts WHERE {where}",
                   "บันทึกร่างที่ยังไม่เปิดเป็นเคส (นับทุกผลิตภัณฑ์)", True),
    }
    tiles = []
    for key in keys:
        label, sql, hint, alert = found[key]
        value = q.one(sql, product=key != "drafts") or 0
        tiles.append(tile(key, label, value, "cases", hint, alert=alert))
    return tiles


LAYOUT = {
    "executive": (["open", "overdue", "s1", "unassigned", "waiting"], ["cases", "sla", "fcr", "handoff"]),
    "team": (["unassigned", "overdue", "at_risk", "waiting", "drafts"],
             ["frt", "mttr", "fcr", "reopen", "complete", "evidence"]),
    "customers": (["open", "overdue"], ["cases", "sla"]),
}


def summary(db, dashboard, team_id=None, month=None, product=None, now=None):
    month = month or current_month(now)
    q = _Query(db, team_id, product)
    live, monthly = LAYOUT[dashboard]
    return {
        "month": month, "month_label": thai_month(month),
        "previous_label": thai_month(previous_month(month)),
        "now": _live(q, live),
        "monthly": _monthly(q, month, monthly),
    }


def first_month(db):
    value = db.execute(text("SELECT MIN(month) FROM rpt_kpi01_case_volume")).scalar()
    return value or current_month()

