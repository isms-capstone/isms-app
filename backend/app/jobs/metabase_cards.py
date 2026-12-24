"""Dashboard content for DSH-03/04 and PRD-06: every card, its SQL, chart form and place.

Chart choices follow the PRD card table (Phase 3) and plain data-viz rules:
- a headline number is a stat tile with its change from the previous month, not a chart;
- trends are lines on one axis; never two y-axes on one chart;
- part-to-whole over time is a stacked (or 100% stacked) column;
- a ranking is a horizontal bar, largest first;
- each product, channel and severity keeps one colour on every chart;
- red is kept for "over SLA" only.
Percentages are returned as fractions (0..1) and shown with Metabase's percent style.

Filters (SQL template tags): month_from / month_to 'YYYY-MM', product = product group
(ExamPlus, GetA, Logbook, บริการอื่น), team_id = number, always LOCKED in the embed token
(0 = all teams, D-20/DSH-06).
"""
import os
from dataclasses import dataclass, field

SITE = os.environ.get("ISMS_SITE_URL", "http://localhost:3100").rstrip("/")
SLA_TARGET = float(os.environ.get("METABASE_SLA_TARGET", "90")) / 100

EXEC, TEAM, CUSTOMERS = "executive", "team", "customers"
PRODUCT_GROUPS = ["ExamPlus", "GetA", "Logbook", "บริการอื่น"]

# Fixed colour per entity (validated categorical slots; see docs/P3-KPI-DASHBOARD.md).
BLUE, ORANGE, AQUA, YELLOW, MAGENTA, GRAY = "#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#9a9a9a"
RED = "#dc3c3d"
# Table highlights: pale tints, so the number on top stays readable.
SOFT_RED, SOFT_YELLOW = "#f6c6c6", "#fde6a6"
PRODUCT_COLOURS = {"ExamPlus": BLUE, "GetA": ORANGE, "Logbook": AQUA, "บริการอื่น": GRAY}
CHANNEL_COLOURS = {"Portal": BLUE, "LINE OA": AQUA, "LINE ส่วนตัว": ORANGE, "LINE Group": YELLOW,
                   "อื่น ๆ": GRAY}
SEVERITY_COLOURS = {"S1 วิกฤต": "#0e3d7e", "S2 สูง": "#2370cd", "S3 ปานกลาง": "#6aabf1",
                    "S4 ต่ำ": "#b6d5f8", "ไม่ระบุ": "#d6d6d6"}

STATUS_TH = {"NEW": "ใหม่", "IN_PROGRESS": "กำลังดำเนินการ", "PENDING_CUSTOMER": "รอลูกค้า",
             "PENDING_EXTERNAL": "รอทีมพัฒนา/ภายนอก", "REOPENED": "เปิดใหม่", "RESOLVED": "แก้ไขแล้ว",
             "CLOSED": "ปิดแล้ว"}
SEVERITY_TH = {"S1": "S1 วิกฤต", "S2": "S2 สูง", "S3": "S3 ปานกลาง", "S4": "S4 ต่ำ"}
TIER_TH = {2: "Tier 2 หน้าด่าน", 1: "Tier 1 ผู้เชี่ยวชาญ", 0: "Tier 0 ทีมพัฒนา"}


def case_sql(column, mapping, otherwise="'—'"):
    whens = " ".join(f"WHEN {column} = {key!r} THEN '{value}'" if isinstance(key, str)
                     else f"WHEN {column} = {key} THEN '{value}'" for key, value in mapping.items())
    return f"CASE {whens} ELSE {otherwise} END"


def where(month="month", product="product_group", team=False, prefix=""):
    """WHERE body with the optional dashboard filters; prefix qualifies columns (e.g. "t.")."""
    clause = f"({{{{team_id}}}} = 0 OR {prefix}team_id = {{{{team_id}}}})" if team else "1 = 1"
    if month:
        clause += f" [[AND {prefix}{month} >= {{{{month_from}}}}]] [[AND {prefix}{month} <= {{{{month_to}}}}]]"
    if product:
        clause += f" [[AND {prefix}{product} = {{{{product}}}}]]"
    return clause


# Thai month label, e.g. "ธ.ค. 69" (Buddhist year, as on the rest of ISMS). Charts use an
# ordinal x-axis in query order, so every month gets a label and none are skipped.
MONTH = ("CONCAT(ELT(CAST(SUBSTRING(month, 6, 2) AS UNSIGNED), 'ม.ค.', 'ก.พ.', 'มี.ค.', 'เม.ย.', 'พ.ค.', "
         "'มิ.ย.', 'ก.ค.', 'ส.ค.', 'ก.ย.', 'ต.ค.', 'พ.ย.', 'ธ.ค.'), ' ', "
         "RIGHT(CAST(SUBSTRING(month, 1, 4) AS UNSIGNED) + 543, 2))")


def ratio(numerator, denominator):
    return f"SUM({numerator}) / NULLIF(SUM({denominator}), 0)"


def col(name, **settings):
    return {f'["name","{name}"]': settings}


def percent(*names, decimals=1):
    out = {}
    for name in names:
        out.update(col(name, number_style="percent", decimals=decimals))
    return out


def month_axis(**extra):
    # auto_split off: Metabase would otherwise put a second y-axis on the right.
    return {"graph.x_axis.scale": "ordinal", "graph.x_axis.title_text": "", "graph.y_axis.auto_split": False,
            **extra}


def series(colours, breakout=None):
    """Fixed colour per entity; with a breakout column the legend also keeps this order."""
    settings = {"series_settings": {name: {"color": colour} for name, colour in colours.items()}}
    if breakout:
        settings["graph.series_order_dimension"] = breakout
        settings["graph.series_order"] = [{"key": name, "name": name, "color": colour, "enabled": True}
                                          for name, colour in colours.items()]
    return settings




@dataclass
class Card:
    dashboard: str
    title: str
    display: str
    sql: str
    layout: tuple  # (col, row, width, height) on Metabase's 24-column grid
    description: str = ""
    settings: dict = field(default_factory=dict)


@dataclass
class Heading:
    dashboard: str
    text: str
    row: int


LINK = {"view_as": "link", "link_text": "{{เลขเคส}}", "link_url": SITE + "/cases/{{ticket_id}}"}

CARDS = [
    # ===================================================================== executive (SRS 12.1)
    Heading(EXEC, "งานเข้าและการปิดทันเวลา รายเดือน", 0),
    Card(EXEC, "ปริมาณเคสรายเดือน แยกผลิตภัณฑ์", "bar", f"""
SELECT {MONTH} AS `เดือน`, product_group AS `ผลิตภัณฑ์`, SUM(cases) AS `เคส`
FROM rpt_kpi01_case_volume WHERE {where()} GROUP BY month, product_group ORDER BY month""",
         (0, 1, 12, 6), "KPI-01, KPI-15 จำนวนเคสต่อเดือน แยก ExamPlus, GetA, Logbook และบริการอื่น",
         month_axis(**{"graph.dimensions": ["เดือน", "ผลิตภัณฑ์"], "graph.metrics": ["เคส"],
                       "stackable.stack_type": "stacked", "graph.y_axis.title_text": "เคส",
                       **series(PRODUCT_COLOURS, "ผลิตภัณฑ์")})),
    Card(EXEC, "ปิดทันเวลา SLA รายเดือน", "line", f"""
SELECT {MONTH} AS `เดือน`, {ratio('met_cases', 'evaluable_cases')} AS `ปิดทันเวลา`
FROM rpt_kpi05_sla WHERE {where()} GROUP BY month HAVING SUM(evaluable_cases) > 0 ORDER BY month""",
         (12, 1, 12, 6), f"KPI-05 เส้นประคือเป้า {SLA_TARGET:.0%} (ตั้งค่าได้ด้วย METABASE_SLA_TARGET)",
         month_axis(**{"graph.dimensions": ["เดือน"], "graph.metrics": ["ปิดทันเวลา"],
                       "graph.show_goal": True, "graph.goal_value": SLA_TARGET, "graph.goal_label": "เป้า",
                       "graph.y_axis.auto_range": False, "graph.y_axis.min": 0, "graph.y_axis.max": 1,
                       "graph.show_values": True, "graph.y_axis.title_text": "",
                       "column_settings": percent("ปิดทันเวลา", decimals=0),
                       **series({"ปิดทันเวลา": BLUE})})),
    Heading(EXEC, "ลูกค้าแจ้งทางไหน และรุนแรงแค่ไหน", 7),
    Card(EXEC, "สัดส่วนช่องทางรายเดือน", "bar", f"""
SELECT {MONTH} AS `เดือน`, channel_group AS `ช่องทาง`, SUM(cases) AS `เคส`
FROM rpt_kpi17_channel_mix WHERE {where()} GROUP BY month, channel_group ORDER BY month""",
         (0, 8, 12, 6), "KPI-17 ใช้ติดตามการลดการพึ่งพา LINE ส่วนตัว (สีส้ม)",
         month_axis(**{"graph.dimensions": ["เดือน", "ช่องทาง"], "graph.metrics": ["เคส"],
                       "stackable.stack_type": "normalized", "graph.y_axis.title_text": "สัดส่วน",
                       **series(CHANNEL_COLOURS, "ช่องทาง")})),
    Card(EXEC, "ความรุนแรงของเคสรายเดือน", "bar", f"""
SELECT {MONTH} AS `เดือน`,
       {case_sql('severity', SEVERITY_TH, "'ไม่ระบุ'")} AS `ความรุนแรง`, SUM(cases) AS `เคส`
FROM rpt_kpi01_case_volume WHERE {where()}
GROUP BY month, severity ORDER BY month, severity""", (12, 8, 12, 6),
         "KPI-01 สัดส่วนความรุนแรงและจำนวนเคส S1 (สีเข้มสุด) ต่อเดือน",
         month_axis(**{"graph.dimensions": ["เดือน", "ความรุนแรง"], "graph.metrics": ["เคส"],
                       "stackable.stack_type": "stacked", "graph.y_axis.title_text": "เคส",
                       **series(SEVERITY_COLOURS, "ความรุนแรง")})),
    Heading(EXEC, "จุดที่ควรเข้าไปดู", 14),
    Card(EXEC, "อายุงานค้าง (เคสที่ยังเปิด)", "bar", f"""
SELECT CONCAT(age_bucket, ' วัน') AS `อายุงาน`,
       SUM(open_cases) - SUM(overdue_cases) AS `ยังไม่เกิน SLA`, SUM(overdue_cases) AS `เกิน SLA แล้ว`
FROM rpt_kpi11_backlog_aging WHERE {where(None)}
GROUP BY age_bucket, age_bucket_order ORDER BY age_bucket_order""", (0, 15, 7, 7),
         "KPI-11 เคสที่ยังเปิดอยู่ ณ ตอนนี้ แยกตามอายุ 0-1, 2-3, 4-7, มากกว่า 7 วัน",
         {"graph.dimensions": ["อายุงาน"], "graph.metrics": ["ยังไม่เกิน SLA", "เกิน SLA แล้ว"],
          "stackable.stack_type": "stacked", "graph.show_values": True, "graph.x_axis.title_text": "",
          "graph.y_axis.title_text": "เคส", **series({"ยังไม่เกิน SLA": "#84b9f3", "เกิน SLA แล้ว": RED})}),
    Card(EXEC, "5 อันดับปัญหาที่เกิดซ้ำ", "table", f"""
SELECT problem_label AS `ปัญหา`, MAX(product_group) AS `ผลิตภัณฑ์`, COUNT(*) AS `เคส`,
       COUNT(DISTINCT organization_id) AS `ลูกค้า`
FROM rpt_case_facts WHERE problem_key IS NOT NULL AND {where('reported_month')}
GROUP BY problem_key, problem_label ORDER BY COUNT(*) DESC, problem_label LIMIT 5""", (7, 15, 10, 7),
         "KPI-12 ชั่วคราว: เคสลูกของเคสร่มเดียวกัน หรือหมวดหมู่ปัญหาเดียวกัน (Known Issue จริงมาใน Phase 5)",
         {"table.column_formatting": [{"columns": ["เคส"], "type": "range", "colors": ["#ffffff", "#84b9f3"],
                                       "min_type": None, "max_type": None}]}),
    Card(EXEC, "รอเฉลี่ยเมื่อส่งต่อ (วัน)", "row", f"""
SELECT tier AS `Tier`, days AS `วันเฉลี่ย` FROM (
  SELECT 1 AS sort, 'Tier 1 ผู้เชี่ยวชาญ' AS tier,
         SUM(tier1_seconds_total) / NULLIF(SUM(tier1_cases), 0) / 86400 AS days
  FROM rpt_kpi07_handoff WHERE {where()}
  UNION ALL
  SELECT 2, 'Tier 0 ทีมพัฒนา', SUM(tier0_seconds_total) / NULLIF(SUM(tier0_cases), 0) / 86400
  FROM rpt_kpi07_handoff WHERE {where()}
) tiers ORDER BY sort""", (17, 15, 7, 7),
         "KPI-07 เคสที่ส่งต่อไปผู้เชี่ยวชาญหรือทีมพัฒนา อยู่ที่ Tier นั้นเฉลี่ยกี่วัน (นับตามปฏิทิน)",
         {"graph.dimensions": ["Tier"], "graph.metrics": ["วันเฉลี่ย"], "graph.show_values": True,
          "graph.x_axis.title_text": "", "graph.y_axis.title_text": "",
          "column_settings": col("วันเฉลี่ย", decimals=1, suffix=" วัน"), **series({"วันเฉลี่ย": BLUE})}),

    Card(EXEC, "เคสแยกประเภท (ช่วงที่เลือก)", "row", f"""
SELECT ticket_type AS `ประเภทเคส`, SUM(cases) AS `เคส` FROM rpt_kpi01_case_volume
WHERE {where()} GROUP BY ticket_type ORDER BY SUM(cases) DESC""", (12, 22, 12, 6),
         "KPI-01 จำนวนเคสแยกประเภท เรียงจากมากไปน้อย",
         {"graph.dimensions": ["ประเภทเคส"], "graph.metrics": ["เคส"], "graph.show_values": True,
          "graph.x_axis.title_text": "", "graph.y_axis.title_text": "", **series({"เคส": BLUE})}),

    Card(EXEC, "ภาระงานแต่ละทีม (คะแนน)", "line", f"""
SELECT {MONTH} AS `เดือน`, COALESCE(team_name, 'ไม่ระบุทีม') AS `ทีม`, SUM(points) AS `คะแนน`
FROM rpt_kpi02_workload WHERE {where()} GROUP BY month, team_name ORDER BY month""", (0, 22, 12, 6),
         "KPI-02 คะแนนตามความรุนแรงเมื่อแก้เคสเสร็จ + คะแนนเมื่อรับเคสที่ถูกส่งต่อ (ไม่ใช่จำนวนเคสดิบ)",
         month_axis(**{"graph.dimensions": ["เดือน", "ทีม"], "graph.metrics": ["คะแนน"],
                       "graph.y_axis.title_text": "คะแนน"})),

    # ===================================================================== team lead (SRS 12.2)
    Heading(TEAM, "คิวที่ต้องจัดการตอนนี้", 0),
    Card(TEAM, "คิวที่ต้องจัดการ: ยังไม่มีผู้รับ และใกล้/เกิน SLA", "table", f"""
SELECT ticket_id, ticket_no AS `เลขเคส`,
       CASE WHEN sla_breached = 1 THEN 'เกิน SLA' WHEN sla_at_risk = 1 THEN 'ใกล้ผิด SLA'
            ELSE 'ยังไม่มีผู้รับ' END AS `เรื่องที่ต้องดู`,
       {case_sql('severity', SEVERITY_TH)} AS `ความรุนแรง`, {case_sql('status', STATUS_TH)} AS `สถานะ`,
       product_group AS `ผลิตภัณฑ์`, COALESCE(assignee_name, '— ยังไม่มีผู้รับ —') AS `ผู้รับ`,
       DATE_FORMAT(DATE_ADD(sla_due_at, INTERVAL 7 HOUR), '%d/%m %H:%i') AS `ครบกำหนด SLA`,
       age_days AS `อายุ (วัน)`
FROM rpt_live_queue WHERE {where(None, team=True)}
ORDER BY sla_remaining_minutes IS NULL, sla_remaining_minutes, age_days DESC""", (0, 1, 24, 8),
         "เรียงตามเวลา SLA ที่เหลือ (เกินแล้วขึ้นก่อน) กดเลขเคสเพื่อเปิดหน้าเคส รีเฟรชทุก 5 นาที",
         {"table.columns": [{"name": "ticket_id", "enabled": False}],
          "column_settings": col("เลขเคส", **LINK),
          "table.column_formatting": [
              {"columns": ["เรื่องที่ต้องดู"], "type": "single", "operator": "=", "value": "เกิน SLA",
               "color": SOFT_RED, "highlight_row": False},
              {"columns": ["เรื่องที่ต้องดู"], "type": "single", "operator": "=", "value": "ใกล้ผิด SLA",
               "color": SOFT_YELLOW, "highlight_row": False}]}),
    Card(TEAM, "รอลูกค้าเกิน 5 วัน และรอฝ่ายภายนอกเกิน 14 วัน", "table", f"""
SELECT ticket_id, ticket_no AS `เลขเคส`, {case_sql('status', STATUS_TH)} AS `สถานะ`,
       {case_sql('severity', SEVERITY_TH)} AS `ความรุนแรง`, product_group AS `ผลิตภัณฑ์`,
       COALESCE(assignee_name, '—') AS `ผู้รับ`, pending_days AS `รอมาแล้ว (วัน)`
FROM rpt_live_waiting WHERE {where(None, team=True)} ORDER BY pending_days DESC""", (0, 9, 24, 5),
         "ควรติดตามลูกค้าหรือฝ่ายภายนอก หรือพิจารณาปิดเคส",
         {"table.columns": [{"name": "ticket_id", "enabled": False}], "column_settings": col("เลขเคส", **LINK)}),

    Heading(TEAM, "ผลงานรายคน (ตามช่วงเดือนที่เลือก)", 14),
    Card(TEAM, "ภาระงานคู่กับคุณภาพ รายบุคคล", "table", f"""
SELECT user_name AS `ผู้รับผิดชอบ`, SUM(points) AS `คะแนน`, SUM(resolved) AS `แก้เสร็จ`,
       SUM(met) / NULLIF(SUM(evaluable), 0) AS `ปิดทันเวลา`,
       SUM(reopened) / NULLIF(SUM(resolved), 0) AS `ถูกเปิดซ้ำ`, SUM(returned) AS `ส่งกลับ`,
       SUM(complete) / NULLIF(SUM(closed), 0) AS `ข้อมูลครบ`, SUM(drafts) AS `ร่าง`
FROM (
  SELECT user_id, user_name, points, 0 AS resolved, 0 AS met, 0 AS evaluable, 0 AS reopened, 0 AS returned,
         0 AS complete, 0 AS closed, 0 AS drafts FROM rpt_kpi02_workload WHERE {where(team=True)}
  UNION ALL SELECT owner_id, owner_name, 0, 0, met_cases, evaluable_cases, 0, 0, 0, 0, 0
  FROM rpt_kpi05_sla WHERE {where(team=True)}
  UNION ALL SELECT user_id, user_name, 0, resolved_count, 0, 0, reopened_count, returned_count, 0, 0, 0
  FROM rpt_kpi06_reopen WHERE {where(team=True)}
  UNION ALL SELECT owner_id, owner_name, 0, 0, 0, 0, 0, 0, complete_cases, resolved_cases, 0
  FROM rpt_kpi09_completeness WHERE {where(team=True)}
  UNION ALL SELECT user_id, user_name, 0, 0, 0, 0, 0, 0, 0, 0, drafts
  FROM rpt_kpi09_drafts WHERE {where(None, None, True)}
) people WHERE user_id IS NOT NULL
GROUP BY user_id, user_name ORDER BY SUM(points) DESC, user_name""", (0, 15, 24, 7),
         "SRS 12.6 ใช้ตัวชี้วัดถ่วงดุลกัน: ปริมาณ (KPI-02) คุณภาพ (KPI-05, 06) และความครบถ้วน (KPI-09)",
         {"column_settings": {**percent("ปิดทันเวลา", "ถูกเปิดซ้ำ", "ข้อมูลครบ", decimals=0)}}),

    Card(TEAM, "คะแนนภาระงานรายบุคคล", "row", f"""
SELECT user_name AS `ผู้รับผิดชอบ`, SUM(points) AS `คะแนน` FROM rpt_kpi02_workload
WHERE user_id IS NOT NULL AND {where(team=True)} GROUP BY user_id, user_name ORDER BY SUM(points) DESC""",
         (0, 22, 12, 6), "KPI-02 ดูคู่กับตารางคุณภาพด้านบนเสมอ อย่าใช้คะแนนอย่างเดียวประเมินคน (SRS 12.6)",
         {"graph.dimensions": ["ผู้รับผิดชอบ"], "graph.metrics": ["คะแนน"], "graph.show_values": True,
          "graph.x_axis.title_text": "", "graph.y_axis.title_text": "", **series({"คะแนน": BLUE})}),
    Card(TEAM, "เคสร่างที่ค้างเติมข้อมูล รายบุคคล", "row", f"""
SELECT user_name AS `ผู้บันทึก`, SUM(drafts) AS `เคสร่าง` FROM rpt_kpi09_drafts
WHERE user_id IS NOT NULL AND {where(None, None, True)} GROUP BY user_id, user_name ORDER BY SUM(drafts) DESC""",
         (12, 22, 12, 6), "KPI-09 เคสร่างที่ยังไม่ได้เติมข้อมูลให้ครบ ณ ตอนนี้",
         {"graph.dimensions": ["ผู้บันทึก"], "graph.metrics": ["เคสร่าง"], "graph.show_values": True,
          "graph.x_axis.title_text": "", "graph.y_axis.title_text": "", **series({"เคสร่าง": BLUE})}),
    Heading(TEAM, "แนวโน้มของทีม รายเดือน", 28),
    Card(TEAM, "เวลาตอบครั้งแรกและเวลาแก้เสร็จ (ชม.)", "line", f"""
SELECT {MONTH} AS `เดือน`, SUM(frt) / NULLIF(SUM(responded), 0) / 3600 AS `ตอบครั้งแรก`,
       SUM(mttr) / NULLIF(SUM(resolved), 0) / 3600 AS `แก้เสร็จ`
FROM (
  SELECT month, frt_seconds_total AS frt, responded_cases AS responded, 0 AS mttr, 0 AS resolved
  FROM rpt_kpi03_first_response WHERE {where(team=True)}
  UNION ALL SELECT month, 0, 0, resolution_seconds_total, resolved_cases
  FROM rpt_kpi04_resolution_time WHERE {where(team=True)}
) speed GROUP BY month ORDER BY month""", (0, 29, 12, 6), "KPI-03, KPI-04 ยิ่งต่ำยิ่งดี",
         month_axis(**{"graph.dimensions": ["เดือน"], "graph.metrics": ["ตอบครั้งแรก", "แก้เสร็จ"],
                       "graph.y_axis.title_text": "ชั่วโมง",
                       **series({"ตอบครั้งแรก": AQUA, "แก้เสร็จ": BLUE}),
                       "column_settings": {**col("ตอบครั้งแรก", decimals=1),
                                           **col("แก้เสร็จ", decimals=1)}})),
    Card(TEAM, "แก้จบในครั้งแรก และถูกเปิดซ้ำ รายเดือน", "line", f"""
SELECT {MONTH} AS `เดือน`, SUM(fcr) / NULLIF(SUM(fcr_base), 0) AS `แก้จบในครั้งแรก`,
       SUM(reopened) / NULLIF(SUM(resolved), 0) AS `ถูกเปิดซ้ำ`
FROM (
  SELECT month, fcr_cases AS fcr, resolved_cases AS fcr_base, 0 AS reopened, 0 AS resolved
  FROM rpt_kpi08_first_contact WHERE {where(team=True)}
  UNION ALL SELECT month, 0, 0, reopened_count, resolved_count
  FROM rpt_kpi06_reopen WHERE {where(team=True)}
) quality GROUP BY month ORDER BY month""", (12, 29, 12, 6),
         "KPI-08 ยิ่งสูงยิ่งดี · KPI-06 ยิ่งต่ำยิ่งดี",
         month_axis(**{"graph.dimensions": ["เดือน"], "graph.metrics": ["แก้จบในครั้งแรก", "ถูกเปิดซ้ำ"],
                       "graph.y_axis.title_text": "", "graph.y_axis.auto_range": False,
                       "graph.y_axis.min": 0, "graph.y_axis.max": 1,
                       **series({"แก้จบในครั้งแรก": AQUA, "ถูกเปิดซ้ำ": ORANGE}),
                       "column_settings": percent("แก้จบในครั้งแรก", "ถูกเปิดซ้ำ", decimals=0)})),
    Card(TEAM, "ความครบของหลักฐานรายเดือน", "line", f"""
SELECT {MONTH} AS `เดือน`, {ratio('evidence_cases', 'cases')} AS `มีหลักฐาน`
FROM rpt_kpi16_evidence WHERE {where(team=True)} GROUP BY month ORDER BY month""", (0, 35, 24, 5),
         "KPI-16 เคสที่มีไฟล์แนบหรือบันทึกการสื่อสารกับลูกค้า",
         month_axis(**{"graph.dimensions": ["เดือน"], "graph.metrics": ["มีหลักฐาน"],
                       "graph.y_axis.auto_range": False, "graph.y_axis.min": 0, "graph.y_axis.max": 1,
                       "graph.show_values": True, "graph.y_axis.title_text": "",
                       "column_settings": percent("มีหลักฐาน", decimals=0), **series({"มีหลักฐาน": BLUE})})),

    # ===================================================================== PRD-06 customers
    Card(CUSTOMERS, "10 ลูกค้าที่มีเคสมากที่สุด แยกผลิตภัณฑ์", "row", f"""
SELECT COALESCE(t.organization_name, '— ไม่ระบุลูกค้า —') AS `ลูกค้า`, t.product_group AS `ผลิตภัณฑ์`,
       SUM(t.cases) AS `เคส`
FROM rpt_prd06_customer_product t
JOIN (SELECT organization_id FROM rpt_prd06_customer_product WHERE {where(team=True)}
      GROUP BY organization_id ORDER BY SUM(cases) DESC LIMIT 10) top10
  ON top10.organization_id <=> t.organization_id
WHERE {where(team=True, prefix='t.')}
GROUP BY t.organization_id, t.organization_name, t.product_group ORDER BY SUM(t.cases) DESC""",
         (0, 0, 24, 7), "PRD-06 ใช้คุยกับลูกค้าแต่ละรายว่ามีเคสผลิตภัณฑ์ไหนมาก",
         {"graph.dimensions": ["ลูกค้า", "ผลิตภัณฑ์"], "graph.metrics": ["เคส"],
          "stackable.stack_type": "stacked", "graph.x_axis.title_text": "", "graph.y_axis.title_text": "",
          **series(PRODUCT_COLOURS)}),
    Card(CUSTOMERS, "รายงานรายลูกค้าแยกผลิตภัณฑ์", "table", f"""
SELECT COALESCE(organization_name, '— ไม่ระบุลูกค้า —') AS `ลูกค้า`, product_name AS `ผลิตภัณฑ์`,
       SUM(cases) AS `เคส`, SUM(resolved_cases) AS `แก้เสร็จ`,
       {ratio('met_cases', 'evaluable_cases')} AS `ปิดทันเวลา`, SUM(workload_points) AS `คะแนนภาระงาน`
FROM rpt_prd06_customer_product WHERE {where(team=True)}
GROUP BY organization_id, organization_name, product_name ORDER BY SUM(cases) DESC, `ลูกค้า`""",
         (0, 7, 24, 9), "PRD-06 เคส การแก้ไข SLA และภาระงาน แยกลูกค้าและผลิตภัณฑ์",
         {"column_settings": percent("ปิดทันเวลา", decimals=0),
          "table.column_formatting": [{"columns": ["ปิดทันเวลา"], "type": "single", "operator": "<",
                                       "value": SLA_TARGET, "color": SOFT_RED, "highlight_row": False}]}),
]

DASHBOARDS = {
    EXEC: ("ISMS · ภาพรวมผู้บริหาร", ["month_from", "month_to", "product"]),
    TEAM: ("ISMS · หัวหน้าทีม", ["team_id", "month_from", "month_to", "product"]),
    CUSTOMERS: ("ISMS · รายลูกค้าแยกผลิตภัณฑ์", ["team_id", "month_from", "month_to", "product"]),
}


def grid_rows(dashboard):
    """Height of a dashboard in grid rows, so ISMS can size the iframe without inner scrolling."""
    bottoms = [item.layout[1] + item.layout[3] for item in CARDS if isinstance(item, Card)
               and item.dashboard == dashboard]
    return max(bottoms, default=0)
