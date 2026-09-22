import os
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1] / "ela_rag_docker"
os.chdir(BACKEND_DIR)
sys.path.insert(0, str(BACKEND_DIR))

from database import engine, metadata, tasks
from sqlalchemy import insert, select


TASK_ROWS = [
    {
        "task_id": 1,
        "task_name": "General Task 1",
        "min_word_count": 150,
        "task_instruction": "You must respond to a situation by writing a letter.",
    },
    {
        "task_id": 2,
        "task_name": "General Task 2",
        "min_word_count": 250,
        "task_instruction": "You must write an essay in response to a question.",
    },
    {
        "task_id": 3,
        "task_name": "Academic Task 1",
        "min_word_count": 150,
        "task_instruction": "You must write a report based on visual information.",
    },
    {
        "task_id": 4,
        "task_name": "Academic Task 2",
        "min_word_count": 250,
        "task_instruction": "You must write an essay in response to a question.",
    },
]


def main():
    metadata.create_all(engine)

    with engine.begin() as conn:
        existing_tasks = conn.execute(select(tasks.c.task_id)).fetchall()

        if existing_tasks:
            print(f"Database tables exist. Found {len(existing_tasks)} task rows; skipping task seed.")
            return

        # Remote hosted environment contained tables already. For local DB, they need to be seeded
        conn.execute(insert(tasks), TASK_ROWS)
        print(f"Database initialized. Seeded {len(TASK_ROWS)} task rows.")


if __name__ == "__main__":
    main()