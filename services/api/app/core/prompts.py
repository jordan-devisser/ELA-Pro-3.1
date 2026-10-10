"""
The purpose of this file is to build the two pieces of text that are sent to Gemini for each piece of student writing.

- build_system_prompt(): our instructions to Gemini. These are the same for every student. They are made of the grading
  instructions plus the official band descriptors for the task being graded (Task 1 or Task 2).
- build_student_prompt(): the material to grade. This is different every time. It is built from database rows: the task
  type, the task question, the student's writing and its word count.

The wording of the instructions lives in app/prompts/*.md, so it can be read and edited without touching any Python.

The student's writing is placed into the student prompt exactly as it is stored in the database. This matters, because
Gemini quotes passages back to us and we later search for those quotes in the stored text.
"""

from functools import lru_cache
from pathlib import Path

from app.models.tables import SubmissionResponses

PROMPTS_DIR = Path(__file__).resolve().parents[1] / "prompts"
INSTRUCTIONS_FILE = "grading_instructions.md"

# Band descriptors are chosen by task number (1 or 2), not task type. Academic and General Training share the same
# Task 2 descriptors.
DESCRIPTOR_FILES = {
    2: "band_descriptors_task2.md"
}

class PromptError(Exception):
    pass

@lru_cache
def _read_prompt_file(file_name: str) -> str:
    return (PROMPTS_DIR / file_name).read_text(encoding="utf-8").strip()

def build_system_prompt(task_number: int) -> str:
    descriptor_file = DESCRIPTOR_FILES.get(task_number)
    if descriptor_file is None:
        raise PromptError(f"No band descriptors have been set up for Task {task_number}")

    return _read_prompt_file(INSTRUCTIONS_FILE) + "\n\n" + _read_prompt_file(descriptor_file)

def build_student_prompt(response: SubmissionResponses) -> str:
    task = response.task
    task_type = task.task_type

    return (
        "<task_details>\n"
        f"Task type: {task_type.name}\n"
        f"Minimum words: {task_type.min_words}\n"
        f"Student's word count: {_describe_word_count(response.word_count, task_type.min_words)}\n"
        "</task_details>\n\n"
        "<task_question>\n"
        f"{task.instruction}\n"
        "</task_question>\n\n"
        "<student_writing>\n"
        f"{response.response_text}\n"
        "</student_writing>"
    )

def _describe_word_count(word_count: int, min_words: int) -> str:
    # The comparison is done here so Gemini is given the answer rather than asked to do arithmetic
    if word_count >= min_words:
        return f"{word_count} (meets the minimum)"
    return f"{word_count} ({min_words - word_count} words under the minimum)"