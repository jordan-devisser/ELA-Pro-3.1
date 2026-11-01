import os
import runpy
from pathlib import Path

from sqlalchemy import create_engine, text


DATABASE_URL = os.environ["DATABASE_URL"]
SEED_SCRIPT = Path(
    "/workspace/database/scripts/seed_dev.py"
)

engine = create_engine(DATABASE_URL, pool_pre_ping=True)


def main() -> None:
    with engine.connect() as connection:
        user_count = connection.scalar(
            text("SELECT count(*) FROM users")
        )

    if user_count and user_count > 0:
        print(
            f"development seed already present: {user_count} users; skipping"
        )
        return

    print("loading development seed data")
    runpy.run_path(str(SEED_SCRIPT), run_name="__main__")

    # Do not consume a developer's Gemini quota for unfinished historical
    # jobs immediately after the first local startup. New jobs created by the
    # developer remain pending and will be processed normally.
    with engine.begin() as connection:
        result = connection.execute(
            text(
                """
                UPDATE grading_jobs
                SET
                    status = 'dead',
                    locked_by = NULL,
                    locked_at = NULL,
                    completed_at = COALESCE(completed_at, now()),
                    last_error = CASE
                        WHEN last_error IS NULL
                        THEN 'Historical seed job disabled during local setup'
                        ELSE last_error
                    END
                WHERE status IN ('pending', 'running')
                """
            )
        )

    print(
        f"development seed loaded; "
        f"{result.rowcount} unfinished historical grading jobs disabled"
    )


if __name__ == "__main__":
    main()