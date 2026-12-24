"""SQL views read by Metabase (DSH-02, SRS 12.4).

Every view reads the summary tables only, exposes additive numerators and
denominators (Metabase sums them across months/teams before dividing), and
has no contact name, phone, e-mail or case subject. Months and age buckets are
precomputed in Python, so the SQL is plain enough to run on MariaDB and on the
SQLite database used by the tests. The migration and the tests both create the
views through create_views(), so pytest checks the exact SQL that ships.
"""
from sqlalchemy import text

M = "rpt_ticket_metrics"
E = "rpt_ticket_event"
COUNTED = "is_counted = 1"


def _flag(column):
    return f"SUM(CASE WHEN {column} = 1 THEN 1 ELSE 0 END)"


VIEWS = {
    # Case-level facts for ad-hoc questions (no subject, no contact data).
    "rpt_case_facts": f"""
        SELECT ticket_id, ticket_no, status, severity, channel_group, ticket_type,
               product_name, product_group, organization_id, organization_name,
               category_name, problem_key, problem_label, team_id, team_name,
               owner_id, owner_name, assignee_id, assignee_name, current_tier,
               reported_at, reported_month, resolved_at, resolved_month,
               age_days, age_bucket, frt_seconds, resolution_seconds,
               sla_breached, sla_evaluable, sla_met, handoff_count,
               first_contact_resolution, fields_complete, has_attachment,
               has_conversation, workload_points
        FROM {M} WHERE {COUNTED}""",
    "rpt_kpi01_case_volume": f"""
        SELECT reported_month AS month, team_id, product_name, product_group,
               channel_group, COALESCE(ticket_type, 'ไม่ระบุ') AS ticket_type,
               COALESCE(severity, 'ไม่ระบุ') AS severity, COUNT(*) AS cases
        FROM {M} WHERE {COUNTED}
        GROUP BY reported_month, team_id, product_name, product_group, channel_group,
                 COALESCE(ticket_type, 'ไม่ระบุ'), COALESCE(severity, 'ไม่ระบุ')""",
    "rpt_kpi02_workload": f"""
        SELECT month, team_id, team_name, user_id, user_name, product_name,
               product_group, kind, SUM(points) AS points, COUNT(*) AS events
        FROM {E} WHERE kind IN ('resolve_credit', 'handoff_in')
        GROUP BY month, team_id, team_name, user_id, user_name, product_name,
                 product_group, kind""",
    "rpt_kpi03_first_response": f"""
        SELECT reported_month AS month, team_id, product_name, product_group, severity,
               COUNT(*) AS responded_cases, SUM(frt_seconds) AS frt_seconds_total
        FROM {M} WHERE {COUNTED} AND frt_seconds IS NOT NULL
        GROUP BY reported_month, team_id, product_name, product_group, severity""",
    "rpt_kpi04_resolution_time": f"""
        SELECT resolved_month AS month, team_id, product_name, product_group, severity,
               COUNT(*) AS resolved_cases, SUM(resolution_seconds) AS resolution_seconds_total
        FROM {M} WHERE {COUNTED} AND is_resolved = 1 AND resolution_seconds IS NOT NULL
        GROUP BY resolved_month, team_id, product_name, product_group, severity""",
    "rpt_kpi05_sla": f"""
        SELECT reported_month AS month, team_id, owner_id, owner_name, product_name, product_group,
               {_flag('sla_evaluable')} AS evaluable_cases,
               {_flag('sla_met')} AS met_cases
        FROM {M} WHERE {COUNTED} AND has_sla = 1
        GROUP BY reported_month, team_id, owner_id, owner_name, product_name, product_group""",
    "rpt_kpi06_reopen": f"""
        SELECT month, team_id, user_id, user_name, product_name, product_group,
               SUM(CASE WHEN kind = 'resolved' THEN 1 ELSE 0 END) AS resolved_count,
               SUM(CASE WHEN kind = 'reopened' THEN 1 ELSE 0 END) AS reopened_count,
               SUM(CASE WHEN kind = 'returned' THEN 1 ELSE 0 END) AS returned_count
        FROM {E} WHERE kind IN ('resolved', 'reopened', 'returned')
        GROUP BY month, team_id, user_id, user_name, product_name, product_group""",
    "rpt_kpi07_handoff": f"""
        SELECT reported_month AS month, team_id, product_name, product_group, COUNT(*) AS cases,
               SUM(CASE WHEN handoff_count > 0 THEN 1 ELSE 0 END) AS handed_off_cases,
               SUM(CASE WHEN tier1_seconds IS NOT NULL THEN 1 ELSE 0 END) AS tier1_cases,
               SUM(COALESCE(tier1_seconds, 0)) AS tier1_seconds_total,
               SUM(CASE WHEN tier0_seconds IS NOT NULL THEN 1 ELSE 0 END) AS tier0_cases,
               SUM(COALESCE(tier0_seconds, 0)) AS tier0_seconds_total
        FROM {M} WHERE {COUNTED}
        GROUP BY reported_month, team_id, product_name, product_group""",
    "rpt_kpi08_first_contact": f"""
        SELECT resolved_month AS month, team_id, product_name, product_group,
               COUNT(*) AS resolved_cases, {_flag('first_contact_resolution')} AS fcr_cases
        FROM {M} WHERE {COUNTED} AND is_resolved = 1
        GROUP BY resolved_month, team_id, product_name, product_group""",
    "rpt_kpi09_completeness": f"""
        SELECT resolved_month AS month, team_id, owner_id, owner_name, product_name, product_group,
               COUNT(*) AS resolved_cases, {_flag('fields_complete')} AS complete_cases
        FROM {M} WHERE {COUNTED} AND is_resolved = 1
        GROUP BY resolved_month, team_id, owner_id, owner_name, product_name, product_group""",
    "rpt_kpi09_drafts": f"""
        SELECT team_id, created_by_id AS user_id, created_by_name AS user_name,
               COUNT(*) AS drafts, MAX(age_days) AS oldest_days
        FROM {M} WHERE is_draft = 1
        GROUP BY team_id, created_by_id, created_by_name""",
    "rpt_kpi10_knowledge_reuse": f"""
        SELECT month, team_id, COUNT(*) AS shown,
               SUM(CASE WHEN detail = 'reuse' THEN 1 ELSE 0 END) AS reused,
               SUM(CASE WHEN detail = 'link' THEN 1 ELSE 0 END) AS linked
        FROM {E} WHERE kind = 'sim_shown'
        GROUP BY month, team_id""",
    "rpt_kpi11_backlog_aging": f"""
        SELECT team_id, product_name, product_group, age_bucket, age_bucket_order,
               COUNT(*) AS open_cases, {_flag('sla_breached')} AS overdue_cases
        FROM {M} WHERE {COUNTED} AND is_open = 1
        GROUP BY team_id, product_name, product_group, age_bucket, age_bucket_order""",
    "rpt_kpi12_recurring_problems": f"""
        SELECT reported_month AS month, team_id, product_name, product_group, problem_key, problem_label,
               COUNT(*) AS cases, COUNT(DISTINCT organization_id) AS customers
        FROM {M} WHERE {COUNTED} AND problem_key IS NOT NULL
        GROUP BY reported_month, team_id, product_name, product_group, problem_key, problem_label""",
    "rpt_kpi15_product": f"""
        SELECT reported_month AS month, team_id, product_name, product_group,
               COUNT(*) AS cases, 0 AS workload_points
        FROM {M} WHERE {COUNTED}
        GROUP BY reported_month, team_id, product_name, product_group
        UNION ALL
        SELECT month, team_id, product_name, product_group, 0 AS cases, SUM(points) AS workload_points
        FROM {E} WHERE kind IN ('resolve_credit', 'handoff_in')
        GROUP BY month, team_id, product_name, product_group""",
    "rpt_kpi16_evidence": f"""
        SELECT reported_month AS month, team_id, product_name, product_group, COUNT(*) AS cases,
               SUM(CASE WHEN has_attachment = 1 OR has_conversation = 1 THEN 1 ELSE 0 END) AS evidence_cases
        FROM {M} WHERE {COUNTED}
        GROUP BY reported_month, team_id, product_name, product_group""",
    "rpt_kpi17_channel_mix": f"""
        SELECT reported_month AS month, team_id, product_name, product_group, channel_group, COUNT(*) AS cases
        FROM {M} WHERE {COUNTED}
        GROUP BY reported_month, team_id, product_name, product_group, channel_group""",
    # Team lead live tables (SRS 12.2): refreshed every five minutes.
    "rpt_live_queue": f"""
        SELECT ticket_id, ticket_no, team_id, product_name, product_group, severity, status, current_tier,
               owner_name, assignee_name, CASE WHEN assignee_id IS NULL THEN 1 ELSE 0 END AS is_unassigned,
               sla_at_risk, sla_breached, sla_due_at, sla_remaining_minutes, age_days
        FROM {M} WHERE {COUNTED} AND is_open = 1
          AND (assignee_id IS NULL OR sla_at_risk = 1 OR sla_breached = 1)""",
    "rpt_live_waiting": f"""
        SELECT ticket_id, ticket_no, team_id, product_name, product_group, severity, status,
               assignee_name, pending_days
        FROM {M} WHERE {COUNTED}
          AND ((status = 'PENDING_CUSTOMER' AND pending_days > 5)
               OR (status = 'PENDING_EXTERNAL' AND pending_days > 14))""",
    # PRD-06: customer x product report.
    "rpt_prd06_customer_product": f"""
        SELECT reported_month AS month, team_id, organization_id, organization_name,
               product_name, product_group, COUNT(*) AS cases,
               {_flag('is_resolved')} AS resolved_cases,
               {_flag('sla_evaluable')} AS evaluable_cases,
               {_flag('sla_met')} AS met_cases,
               SUM(workload_points) AS workload_points
        FROM {M} WHERE {COUNTED}
        GROUP BY reported_month, team_id, organization_id, organization_name, product_name, product_group""",
}


def create_views(connection):
    for name, body in VIEWS.items():
        connection.execute(text(f"DROP VIEW IF EXISTS {name}"))
        connection.execute(text(f"CREATE VIEW {name} AS {body}"))


def drop_views(connection):
    for name in reversed(list(VIEWS)):
        connection.execute(text(f"DROP VIEW IF EXISTS {name}"))
