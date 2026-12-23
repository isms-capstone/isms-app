"""DSH-01: SQL that (re)creates the read-only Metabase account `isms_report`.

It may SELECT the rpt_* views listed in reporting_views.VIEWS and nothing else:
no base tables (ticket, contact, users…), not even rpt_ticket_metrics, and no
writes. The views run as their definer (MariaDB default SQL SECURITY DEFINER),
so the account needs no rights on the tables underneath.

Usage (prints SQL; scripts/report_db_user.sh pipes it into the db container as root):
    ISMS_REPORT_DB_PASSWORD=... python -m app.services.reporting_grants
"""
import os
import re
import sys

from app.core.config import settings
from app.services.reporting_views import VIEWS

USER = "isms_report"
NAME = re.compile(r"^[A-Za-z0-9_]+$")


def quote(value):
    return "'" + value.replace("\\", "\\\\").replace("'", "''") + "'"


def grant_sql(password, database=None, host="%"):
    database = database or settings.MARIADB_DB
    if not NAME.match(database):
        raise ValueError("database name must be letters, digits or _")
    if len(password) < 16:
        raise ValueError("ISMS_REPORT_DB_PASSWORD must be at least 16 characters")
    account = f"{quote(USER)}@{quote(host)}"
    lines = [
        f"CREATE USER IF NOT EXISTS {account} IDENTIFIED BY {quote(password)};",
        f"ALTER USER {account} IDENTIFIED BY {quote(password)};",
        # Start from nothing so a stale grant can never survive a re-run.
        f"REVOKE ALL PRIVILEGES, GRANT OPTION FROM {account};",
    ]
    lines += [f"GRANT SELECT ON `{database}`.`{view}` TO {account};" for view in VIEWS]
    lines.append("FLUSH PRIVILEGES;")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    secret = os.environ.get("ISMS_REPORT_DB_PASSWORD", "")
    try:
        sys.stdout.write(grant_sql(secret))
    except ValueError as error:
        sys.exit(f"reporting_grants: {error}")
