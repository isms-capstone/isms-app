"""DSH-04 / EXE-01..03: build the ISMS dashboards in Metabase through its REST API (D-21).

Idempotent: re-running updates the same database connection, collection, cards
and dashboards (matched by name) instead of creating copies. Run it with
scripts/metabase_setup.py, which passes the settings from .env into the app
container.

Every card is native SQL over the rpt_* views. Filters are SQL template tags:
  month_from / month_to   'YYYY-MM' (optional)
  product                 product group: ExamPlus, GetA, Logbook, บริการอื่น (optional dropdown)
  team_id                 number, required on team dashboards and always LOCKED
                          in the embed token: 0 = all teams, else one team.
"""
import os
import sys
import uuid
from datetime import UTC, datetime

import httpx
from sqlalchemy import func, select

from app.db.models.reporting import ReportDashboard, TicketMetrics
from app.db.session import SessionLocal
from app.jobs.metabase_cards import CARDS, DASHBOARDS, PRODUCT_GROUPS, Card, Heading

COLLECTION = "ISMS Dashboards"
DATABASE = "ISMS Reporting"


# --------------------------------------------------------------------------- content

THAI_MONTHS = ["ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.", "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."]
TAG_LABELS = {"month_from": "ตั้งแต่เดือน", "month_to": "ถึงเดือน", "product": "ผลิตภัณฑ์", "team_id": "ทีม"}


def tags(sql):
    found = {}
    for name, label in TAG_LABELS.items():
        if "{{" + name + "}}" in sql:
            tag = {"id": str(uuid.uuid5(uuid.NAMESPACE_URL, "isms-tag-" + name)), "name": name,
                   "display-name": label, "type": "text"}
            if name == "team_id":
                tag.update(type="number", required=True, default="0")
            found[name] = tag
    return found


def month_options(first_month, ahead=12):
    """Dropdown values 'YYYY-MM' labelled in Thai (Buddhist year), from the first data month onwards."""
    year, month = (int(part) for part in first_month.split("-"))
    today = datetime.now(UTC)
    last = (today.year * 12 + today.month - 1) + ahead
    options = []
    while year * 12 + month - 1 <= last:
        options.append([f"{year:04d}-{month:02d}", f"{THAI_MONTHS[month - 1]} {year + 543}"])
        month += 1
        if month == 13:
            year, month = year + 1, 1
    current = len(options) - ahead
    # This month first, back to the first month with data; future months (so the list
    # keeps working without re-running setup every month) go to the end.
    return list(reversed(options[:current])) + options[current:]


def parameters(keys, months):
    static = {"values_query_type": "list", "values_source_type": "static-list"}
    catalogue = {
        "month_from": {"name": "ตั้งแต่เดือน", "slug": "month_from", "type": "string/=", "sectionId": "string",
                       **static, "values_source_config": {"values": months}},
        "month_to": {"name": "ถึงเดือน", "slug": "month_to", "type": "string/=", "sectionId": "string",
                     **static, "values_source_config": {"values": months}},
        "product": {"name": "ผลิตภัณฑ์", "slug": "product", "type": "string/=", "sectionId": "string",
                    **static, "values_source_config": {"values": [[name, name] for name in PRODUCT_GROUPS]}},
        "team_id": {"name": "ทีม", "slug": "team_id", "type": "number/=", "sectionId": "number", "default": [0]},
    }
    return [{"id": key, **catalogue[key]} for key in keys]


# --------------------------------------------------------------------------- API

class Metabase:
    def __init__(self, url):
        self.http = httpx.Client(base_url=url.rstrip("/"), timeout=60)

    def call(self, method, path, **kwargs):
        response = self.http.request(method, "/api" + path, **kwargs)
        if response.status_code >= 400:
            raise SystemExit(f"Metabase {method} {path} → {response.status_code}: {response.text[:300]}")
        return response.json() if response.content else None

    def login(self, email, password):
        properties = self.call("GET", "/session/properties")
        if properties.get("has-user-setup") is False:
            result = self.call("POST", "/setup", json={
                "token": properties["setup-token"],
                "user": {"first_name": "ISMS", "last_name": "Admin", "email": email, "password": password,
                         "site_name": "ISMS Reports"},
                "prefs": {"site_name": "ISMS Reports", "site_locale": "th", "allow_tracking": False},
            })
            print("Metabase: first-time setup done")
            session = result["id"]
        else:
            session = self.call("POST", "/session", json={"username": email, "password": password})["id"]
        self.http.headers["X-Metabase-Session"] = session

    def setting(self, key, value):
        self.call("PUT", f"/setting/{key}", json={"value": value})


def ensure_database(api, password):
    details = {"host": os.environ.get("METABASE_DB_HOST", "db"), "port": 3306,
               "dbname": os.environ.get("MARIADB_DB", "isms_db"), "user": "isms_report",
               "password": password, "ssl": False, "additional-options": "useUnicode=true&characterEncoding=UTF-8"}
    body = {"engine": "mysql", "name": DATABASE, "details": details, "is_full_sync": True,
            "auto_run_queries": True, "refingerprint": False}
    existing = [db for db in api.call("GET", "/database")["data"] if db["name"] == DATABASE]
    if existing:
        database_id = existing[0]["id"]
        api.call("PUT", f"/database/{database_id}", json=body)
    else:
        database_id = api.call("POST", "/database", json=body)["id"]
    api.call("POST", f"/database/{database_id}/sync_schema")
    return database_id


def ensure_collection(api):
    for collection in api.call("GET", "/collection"):
        if collection.get("name") == COLLECTION and not collection.get("archived"):
            return collection["id"]
    return api.call("POST", "/collection", json={"name": COLLECTION, "color": "#509EE3"})["id"]


def ensure_card(api, existing, database_id, collection_id, card):
    body = {
        "name": card.title, "display": card.display, "collection_id": collection_id,
        "description": card.description or None, "visualization_settings": card.settings,
        "dataset_query": {"type": "native", "database": database_id,
                          "native": {"query": card.sql.strip(), "template-tags": tags(card.sql)}},
        "enable_embedding": False,
    }
    key = (card.dashboard, card.title)
    if key in existing:
        api.call("PUT", f"/card/{existing[key]}", json=body)
        return existing[key]
    return api.call("POST", "/card", json=body)["id"]


def heading(index, item):
    return {"id": -(1000 + index), "card_id": None, "col": 0, "row": item.row, "size_x": 24, "size_y": 1,
            "parameter_mappings": [], "series": [],
            "visualization_settings": {"text": item.text, "virtual_card": {
                "name": None, "display": "heading", "visualization_settings": {}, "dataset_query": {},
                "archived": False}, "dashcard.background": False}}


def ensure_dashboard(api, existing, collection_id, key, placed, months):
    name, parameter_keys = DASHBOARDS[key]
    if name in existing:
        dashboard_id = existing[name]
    else:
        dashboard_id = api.call("POST", "/dashboard", json={"name": name, "collection_id": collection_id})["id"]
    dashcards = []
    for index, (item, card_id) in enumerate(placed):
        if isinstance(item, Heading):
            dashcards.append(heading(index, item))
            continue
        col, row, width, height = item.layout
        mappings = [{"parameter_id": slug, "card_id": card_id, "target": ["variable", ["template-tag", slug]]}
                    for slug in parameter_keys if "{{" + slug + "}}" in item.sql]
        dashcards.append({"id": -(index + 1), "card_id": card_id, "col": col, "row": row, "size_x": width,
                          "size_y": height, "parameter_mappings": mappings, "visualization_settings": {}})
    # team_id is locked: the value only ever comes from the token ISMS signs (DSH-06).
    embedding = {slug: ("locked" if slug == "team_id" else "enabled") for slug in parameter_keys}
    api.call("PUT", f"/dashboard/{dashboard_id}", json={
        "parameters": parameters(parameter_keys, months), "dashcards": dashcards, "enable_embedding": True,
        "embedding_params": embedding, "width": "full",
        "description": "สร้างโดย scripts/metabase_setup.py — แก้ที่ backend/app/jobs/metabase_cards.py แล้วรันซ้ำ",
    })
    return dashboard_id


def main():
    env = {key: os.environ.get(key, "") for key in (
        "METABASE_INTERNAL_URL", "METABASE_ADMIN_EMAIL", "METABASE_ADMIN_PASSWORD",
        "METABASE_EMBED_SECRET", "ISMS_REPORT_DB_PASSWORD", "METABASE_SITE_URL")}
    missing = [key for key in env if not env[key] and key != "METABASE_INTERNAL_URL"]
    if missing:
        sys.exit("metabase_setup: missing " + ", ".join(missing))
    if len(env["METABASE_EMBED_SECRET"]) < 64:
        sys.exit("metabase_setup: METABASE_EMBED_SECRET must be 64 hex characters (openssl rand -hex 32)")
    api = Metabase(env["METABASE_INTERNAL_URL"] or "http://metabase:3000")
    api.login(env["METABASE_ADMIN_EMAIL"], env["METABASE_ADMIN_PASSWORD"])
    api.setting("site-url", env["METABASE_SITE_URL"])
    api.setting("enable-embedding-static", True)
    api.setting("embedding-secret-key", env["METABASE_EMBED_SECRET"])
    api.setting("report-timezone", "Asia/Bangkok")
    database_id = ensure_database(api, env["ISMS_REPORT_DB_PASSWORD"])
    collection_id = ensure_collection(api)
    cards = [card for card in api.call("GET", "/card", params={"f": "all"})
             if card.get("collection_id") == collection_id and not card.get("archived")]
    on_dashboard = {}
    for item in api.call("GET", "/dashboard"):
        if item.get("collection_id") == collection_id and not item.get("archived"):
            on_dashboard[item["name"]] = item["id"]
    names = {name: key for key, (name, _) in DASHBOARDS.items()}
    existing_cards = {}
    for dashboard_name, dashboard_id in on_dashboard.items():
        for dashcard in api.call("GET", f"/dashboard/{dashboard_id}").get("dashcards", []):
            if dashcard.get("card_id") and dashboard_name in names:
                existing_cards[(names[dashboard_name], dashcard["card"]["name"])] = dashcard["card_id"]
    with SessionLocal() as db:
        first = db.scalar(select(func.min(TicketMetrics.reported_month))) or datetime.now(UTC).strftime("%Y-%m")
    months = month_options(first)
    placed = {key: [] for key in DASHBOARDS}
    used = set()
    for item in CARDS:
        card_id = None
        if isinstance(item, Card):
            card_id = ensure_card(api, existing_cards, database_id, collection_id, item)
            used.add(card_id)
        placed[item.dashboard].append((item, card_id))
    ids = {key: ensure_dashboard(api, on_dashboard, collection_id, key, items, months)
           for key, items in placed.items()}
    for card in cards:  # cards from an older layout: archive, never delete
        if card["id"] not in used:
            api.call("PUT", f"/card/{card['id']}", json={"archived": True})
    now = datetime.now(UTC).replace(tzinfo=None)
    with SessionLocal() as db:
        for key, metabase_id in ids.items():
            row = db.scalar(select(ReportDashboard).where(ReportDashboard.key == key))
            if row is None:
                db.add(ReportDashboard(key=key, metabase_id=metabase_id, updated_at=now))
            else:
                row.metabase_id, row.updated_at = metabase_id, now
        db.commit()
    for key, metabase_id in ids.items():
        count = sum(isinstance(item, Card) for item, _ in placed[key])
        print(f"dashboard {key}: Metabase id {metabase_id}, {count} cards, embedding on")


if __name__ == "__main__":
    main()
