"""
The purpose of this file is to build the two pieces of text that are sent to Gemini for each piece of student writing.

- build_system_prompt(): our instructions to Gemini. These are the same for every student who answers the same type of task.
  They are made of the grading instructions, the band descriptors for the task (Task 1 or Task 2), and for Task 1, extra
  guidance for the Academic or General Training version of the task.
- build_student_prompt(): the material to grade. This is different every time. It is built from database rows: the task
  type, the task question, the student's writing and its word count. For writing under the minimum, it also tells Gemini
  the length penalty our code will apply afterwards (see app/core/grading_rules.py), so Gemini does not apply one too.

The wording of the instructions lives in app/prompts/*.md, so it can be read and edited without touching any Python.

The student's writing is placed into the student prompt exactly as it is stored in the database. This matters, because
Gemini quotes passages back to us and we later search for those quotes in the stored text.

IMPORTANT: Academic Task 1 is currently graded WITHOUT the visual (chart, graph, table, map or diagram) that the student
described, because tasks do not have images stored yet. The Academic Task 1 guidance tells Gemini not to judge the accuracy
of figures it cannot see, so Task Achievement grades for Academic Task 1 are less reliable than for the other task types.
When task images are available (tasks.image_url), they should be sent to Gemini alongside the student prompt, and that part
of the guidance should be removed.
"""

from functools import lru_cache
from pathlib import Path

from app.core.grading_rules import describe_length_rule, length_rule
from app.models.tables import SubmissionResponses

PROMPTS_DIR = Path(__file__).resolve().parents[1] / "prompts"
INSTRUCTIONS_FILE = "grading_instructions.md"

# The prompt files added after the grading instructions, for each task_types.id. Only task types listed here are graded;
# grading jobs for any other task type stay 'pending' until they are added.
TASK_TYPE_PROMPT_FILES = {
    1: ["band_descriptors_task1.md", "task_guidance_academic_task1.md"],  # Academic Task 1 (graded without the visual, see above)
    2: ["band_descriptors_task2.md"],                                      # Academic Task 2
    3: ["band_descriptors_task1.md", "task_guidance_general_task1.md"],   # General Training Task 1
    4: ["band_descriptors_task2.md"]                                       # General Training Task 2
}

class PromptError(Exception):
    pass

@lru_cache
def _read_prompt_file(file_name: str) -> str:
    return (PROMPTS_DIR / file_name).read_text(encoding="utf-8").strip()

def gradable_task_type_ids() -> list[int]:
    return sorted(TASK_TYPE_PROMPT_FILES)

def build_system_prompt(task_type_id: int) -> str:
    prompt_files = TASK_TYPE_PROMPT_FILES.get(task_type_id)
    if prompt_files is None:
        raise PromptError(f"No prompts have been set up for task type {task_type_id}")

    return "\n\n".join(_read_prompt_file(file_name) for file_name in [INSTRUCTIONS_FILE, *prompt_files])

def build_student_prompt(response: SubmissionResponses) -> str:
    task = response.task
    task_type = task.task_type
    length_note = describe_length_rule(task_type.task_number, length_rule(task_type.task_number, response.word_count))

    return (
        "<task_details>\n"
        f"Task type: {task_type.name}\n"
        f"Minimum words: {task_type.min_words}\n"
        f"Student's word count: {_describe_word_count(response.word_count, task_type.min_words)}\n"
        + (f"Length penalty: {length_note}\n" if length_note else "")
        + "</task_details>\n\n"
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