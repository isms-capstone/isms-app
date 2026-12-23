#!/usr/bin/env python3
"""DSH-04: create or update the ISMS dashboards in Metabase (idempotent).

Reads .env, then runs backend/app/jobs/metabase_setup.py inside the app container,
which reaches Metabase at http://metabase:3000 and MariaDB as isms_report.
Prints no secrets. Run scripts/report_db_user.sh first.

    python3 scripts/metabase_setup.py
    COMPOSE_FILES="-f docker-compose.yml -f docker-compose.prod.yml" python3 scripts/metabase_setup.py
"""
import os
import shlex
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PASS_THROUGH = ("METABASE_ADMIN_EMAIL", "METABASE_ADMIN_PASSWORD", "METABASE_EMBED_SECRET",
                "ISMS_REPORT_DB_PASSWORD", "METABASE_SITE_URL", "ISMS_SITE_URL", "METABASE_SLA_TARGET",
                "METABASE_INTERNAL_URL")


def load_env(path):
    values = {}
    if path.exists():
        for line in path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def main():
    env = {**load_env(ROOT / ".env"), **os.environ}
    files = shlex.split(env.get("COMPOSE_FILES", "-f docker-compose.yml -f docker-compose.override.yml"))
    command = ["docker", "compose", *files, "exec", "-T"]
    child_env = dict(os.environ)
    for key in PASS_THROUGH:
        if env.get(key):
            child_env[key] = env[key]
            command += ["-e", key]  # value travels through the environment, not the command line
    command += ["app", "python", "-m", "app.jobs.metabase_setup"]
    sys.exit(subprocess.call(command, cwd=ROOT, env=child_env))


if __name__ == "__main__":
    main()
