import hashlib
import os
import re
from pathlib import Path

import psycopg2


MIGRATION_DIR = Path("/workspace/database/migrations")
LOCK_ID = 3013202601

# Some existing migrations contain explicit BEGIN/COMMIT statements. Remove
# those outer controls so each file and its ledger entry can be committed in
# one transaction by this runner.
TRANSACTION_CONTROL = re.compile(
    r"^\s*(?:BEGIN|COMMIT)\s*;\s*$",
    flags=re.IGNORECASE | re.MULTILINE,
)


def normalise_sql(sql: str) -> str:
    return TRANSACTION_CONTROL.sub("", sql)


def main() -> None:
    database_url = os.environ["DATABASE_URL"]
    migrations = sorted(MIGRATION_DIR.glob("*.sql"))

    if not migrations:
        raise RuntimeError(f"No SQL migrations found in {MIGRATION_DIR}")

    connection = psycopg2.connect(database_url)

    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_lock(%s)", (LOCK_ID,))
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS local_schema_migrations (
                    name TEXT PRIMARY KEY,
                    sha256 CHAR(64) NOT NULL,
                    applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
                )
                """
            )
        connection.commit()

        for migration in migrations:
            raw_sql = migration.read_text(encoding="utf-8")
            checksum = hashlib.sha256(
                raw_sql.encode("utf-8")
            ).hexdigest()

            try:
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT sha256
                        FROM local_schema_migrations
                        WHERE name = %s
                        """,
                        (migration.name,),
                    )
                    row = cursor.fetchone()

                    if row is not None:
                        if row[0] != checksum:
                            raise RuntimeError(
                                f"{migration.name} was changed after it was "
                                "applied. Add a new migration or reset the "
                                "local database volume."
                            )

                        print(f"already applied: {migration.name}")
                        connection.rollback()
                        continue

                    cursor.execute(normalise_sql(raw_sql))
                    cursor.execute(
                        """
                        INSERT INTO local_schema_migrations (name, sha256)
                        VALUES (%s, %s)
                        """,
                        (migration.name, checksum),
                    )

                connection.commit()
                print(f"applied: {migration.name}")

            except Exception:
                connection.rollback()
                raise

    finally:
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_unlock(%s)", (LOCK_ID,))
            connection.commit()
        except Exception:
            connection.rollback()
        finally:
            connection.close()


if __name__ == "__main__":
    main()