"""
Load the dev seed CSVs into the database.

Each file in seed/dev/ is named <order>_<table>.csv, e.g. 01_users.csv.
Column headers must match the table's column names. Empty cells become NULL.
Files load in name order, so parents (users) come before children (submissions).

audit_log.csv is the exception: it loads last. Loading the other CSVs fires the
audit triggers, which log every seeded row as if it had just been inserted. Those
rows are cleared first, so the activity log only has the made-up history in
audit_log.csv.

DEV ONLY: this empties every table that has a CSV before loading it.

python database/scripts/seed_dev.py
"""

import csv
import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import URL, create_engine, text

DB_DIR = Path(__file__).resolve().parents[1]
SEED_DIR = DB_DIR / "seed" / "dev"
AUDIT_TABLE = "audit_log"

load_dotenv(DB_DIR.parent / "services" / "api" / ".env")
engine = create_engine(os.environ["DATABASE_URL"])

files = sorted(SEED_DIR.glob("*.csv"))
tables = [f.stem.split("_", 1)[1] for f in files] # Remove the order prefix from the filename to get the table name.


def load(conn, file, table):
    with open(file, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        return

    # Empty cell -> NULL
    rows = [{k: (v if v != "" else None) for k, v in r.items()} for r in rows]

    # Insert the rows. OVERRIDING SYSTEM VALUE lets us supply our own ids.
    cols = list(rows[0].keys())
    conn.execute(
        text(f"INSERT INTO {table} ({', '.join(cols)}) OVERRIDING SYSTEM VALUE "
             f"VALUES ({', '.join(':' + c for c in cols)})"),
        rows,
    )

    # Move the id counter past our ids, so the app's next insert doesn't clash.
    if "id" in cols:
        conn.execute(text(
            f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), "
            f"(SELECT max(id) FROM {table}))"
        ))

    print(f"{table}: {len(rows)} rows")


with engine.begin() as conn:
    # Empty the tables. CASCADE also empties anything pointing at them (e.g. audit_log).
    # Reference tables like countries have no CSV, so they are untouched.
    conn.execute(text(f"TRUNCATE {', '.join(tables)} RESTART IDENTITY CASCADE"))

    for file, table in zip(files, tables):
        if table != AUDIT_TABLE:
            load(conn, file, table)

    # Loading the CSVs fired the audit triggers. Clear that out, then load the seeded activity history (if any).
    conn.execute(text(f"TRUNCATE {AUDIT_TABLE} RESTART IDENTITY"))

    for file, table in zip(files, tables):
        if table == AUDIT_TABLE:
            load(conn, file, table)