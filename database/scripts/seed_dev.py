"""
Load the dev seed CSVs into the database.

Each file in seed/dev/ is named <order>_<table>.csv, e.g. 01_users.csv.
Column headers must match the table's column names. Empty cells become NULL.
Files load in name order, so parents (users) come before children (submissions).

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

load_dotenv(DB_DIR.parent / "services" / "api" / ".env")
engine = create_engine(URL.create(
    "postgresql+psycopg2",
    host=os.environ["DB_HOST"],
    port=int(os.environ.get("DB_PORT", 5432)),
    database=os.environ["DB_NAME"],
    username=os.environ["DB_USER"],
    password=os.environ["DB_PASSWORD"],
    query={"sslmode": "require"},
))

files = sorted(SEED_DIR.glob("*.csv"))
tables = [f.stem.split("_", 1)[1] for f in files] # Remove the order prefix from the filename to get the table name.

with engine.begin() as conn:
    # Empty the tables. CASCADE also empties anything pointing at them (e.g. audit_log).
    # Reference tables like countries have no CSV, so they are untouched.
    conn.execute(text(f"TRUNCATE {', '.join(tables)} RESTART IDENTITY CASCADE"))

    for file, table in zip(files, tables):
        with open(file, encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        if not rows:
            continue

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