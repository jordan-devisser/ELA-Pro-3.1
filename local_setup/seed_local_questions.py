import os
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1] / "ela_rag_docker"
os.chdir(BACKEND_DIR)
sys.path.insert(0, str(BACKEND_DIR))

from database import engine, questions
from sqlalchemy import insert, select


QUESTION_ROWS = [
    {
        "task_id": 2,
        "question_text": "Some people believe that technology has made communication easier, while others think it has made people less connected. Discuss both views and give your own opinion.",
        "iscustom": False,
    },
    {
        "task_id": 2,
        "question_text": "Some people think that students should learn practical skills at school, while others believe academic subjects are more important. Discuss both views and give your opinion.",
        "iscustom": False,
    },
    {
        "task_id": 1,
        "question_text": "You recently stayed at a hotel and left an item behind. Write a letter to the hotel manager explaining what happened and asking for help.",
        "iscustom": False,
    },
    {
        "task_id": 4,
        "question_text": "Some people believe that universities should focus on employment skills, while others think they should focus on academic knowledge. Discuss both views and give your opinion.",
        "iscustom": False,
    },
]


def main():
    inserted = 0

    with engine.begin() as conn:
        for row in QUESTION_ROWS:
            existing = conn.execute(
                select(questions.c.question_id).where(
                    questions.c.task_id == row["task_id"],
                    questions.c.question_text == row["question_text"],
                )
            ).fetchone()

            if existing:
                continue

            conn.execute(insert(questions), row)
            inserted += 1

    print(f"Seed complete. Inserted {inserted} missing question rows.")


if __name__ == "__main__":
    main()