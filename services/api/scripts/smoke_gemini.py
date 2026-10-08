"""
Grade one piece of student writing from the database with Gemini and print the grade that comes back.

DEV ONLY: this is a quick way to try the prompts against real writing. It reads from the database (submission_responses,
tasks and task_types) but never writes to it.

Run from services/api:  python -m scripts.smoke_gemini <submission_responses id>
"""

import sys

from app.core.gemini import GeminiError, request_grade
from app.core.prompts import PromptError, build_student_prompt, build_system_prompt
from app.core.settings import get_settings
from app.db.session import SessionLocal
from app.models.tables import SubmissionResponses
from app.schemas.grading import CRITERIA_IDS

if len(sys.argv) != 2 or not sys.argv[1].isdigit():
    sys.exit("Usage: python -m scripts.smoke_gemini <submission_responses id>")

response_id = int(sys.argv[1])

with SessionLocal() as db:
    response = db.get(SubmissionResponses, response_id)
    if response is None:
        sys.exit(f"No submission_responses row has id {response_id}")

    try:
        system_prompt = build_system_prompt(response.task.task_type.task_number)
    except PromptError as exc:
        sys.exit(f"Cannot build the system prompt: {exc}")

    student_prompt = build_student_prompt(response)
    student_writing = response.response_text

print(f"Model: {get_settings().gemini_model}")
print(f"System prompt: {len(system_prompt)} characters")
print("----- STUDENT PROMPT -----")
print(student_prompt)
print("----- GRADE -----")

try:
    grade = request_grade(system_prompt, student_prompt)
except GeminiError as exc:
    sys.exit(f"FAILED (retryable={exc.retryable}): {exc}")

print(grade.model_dump_json(indent=2))

# Every quote must appear word for word in the stored writing, or we cannot work out where to highlight it later
print("----- QUOTE CHECK -----")
missing_count = 0
for criterion in CRITERIA_IDS:
    for annotation in getattr(grade.criteria, criterion).annotations:
        if annotation.quote not in student_writing:
            missing_count += 1
            print(f"NOT FOUND ({criterion}): {annotation.quote}")
print(f"{missing_count} quote(s) not found in the student's writing")