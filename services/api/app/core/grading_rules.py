"""
The purpose of this file is to hold the client's rules for writing that is too short, or is not a real attempt at the task.
These rules are applied by our code, not left to Gemini, so they are applied the same way every time.

1) Very short or empty writing is not sent to Gemini at all (see app/workers/grading_jobs.py):

- No words at all: band 0 on every criterion (the task was not attempted).
- 20 words or fewer: band 1 on every criterion.
- 20 or fewer DIFFERENT words, however long the writing is: band 1 on every criterion. This catches writing such as one word
  pasted thousands of times. It has no more language to assess than a 20-word answer, but its length would otherwise hide that.

2) Writing under the task's minimum loses marks for Task Achievement (Task 1) or Task Response (Task 2) only. Gemini grades
the writing on what is there, and is told NOT to lower any band for length itself. The penalty is then applied to its grade by
apply_length_rule(). For the shortest answers, Gemini is also told to check Lexical Resource and Grammatical Range and Accuracy
against the Band 3 descriptors. That is a judgement about the language, so it is left to Gemini rather than applied as a cap.

    Task 1 (minimum 150)   Task 2 (minimum 250)   Task Achievement / Task Response
    150 or more            250 or more            no change
    120 to 149             200 to 249             1 band lower
    90 to 119              150 to 199             at most band 5
    21 to 89               21 to 149              at most band 4 (and check the other two criteria against Band 3)
"""

from dataclasses import dataclass

from app.schemas.grading import GeminiCriteria, GeminiCriterionGrade, GeminiGrade

# Writing with this many words (or different words) or fewer gets band 1 on every criterion
MINIMAL_RESPONSE_WORDS = 20

@dataclass(frozen=True)
class LengthRule:
    reduce_by: int = 0
    max_band: int | None = None
    check_band_3: bool = False   # Also check Lexical Resource and Grammatical Range and Accuracy against the Band 3 descriptors

    @property
    def applies(self) -> bool:
        return self.reduce_by > 0 or self.max_band is not None

NO_PENALTY = LengthRule()

# For each task number, the lowest word count each rule starts at, from the top. Below the last one is a minimal response.
LENGTH_RULES: dict[int, list[tuple[int, LengthRule]]] = {
    1: [
        (150, NO_PENALTY),
        (120, LengthRule(reduce_by=1)),
        (90, LengthRule(max_band=5)),
        (MINIMAL_RESPONSE_WORDS + 1, LengthRule(max_band=4, check_band_3=True))
    ],
    2: [
        (250, NO_PENALTY),
        (200, LengthRule(reduce_by=1)),
        (150, LengthRule(max_band=5)),
        (MINIMAL_RESPONSE_WORDS + 1, LengthRule(max_band=4, check_band_3=True))
    ]
}

# What the first criterion is called for each task number
TASK_CRITERION_NAMES = {1: "Task Achievement", 2: "Task Response"}

BLANK_RESPONSE_COMMENT = "No writing was submitted for this task, so this criterion could not be assessed."
BLANK_RESPONSE_SUMMARY = "No writing was submitted for this task. Write a response next time to receive feedback and a band score."

SHORT_RESPONSE_COMMENT = (
    "Your response is 20 words or fewer, which is too short to show your writing for this criterion, so it receives the "
    "lowest band."
)
SHORT_RESPONSE_SUMMARY = (
    "Your response was too short to be assessed. Aim to write at least the minimum number of words, so you can show what "
    "you can do."
)
REPEATED_RESPONSE_COMMENT = (
    "Your response repeats a very small number of words, so it does not show your writing for this criterion and receives "
    "the lowest band."
)
REPEATED_RESPONSE_SUMMARY = (
    "Your response does not answer the question: it repeats the same few words. Write your own answer to the task to "
    "receive feedback and a band score."
)

def is_minimal_response(word_count: int, distinct_word_count: int) -> bool:
    return word_count <= MINIMAL_RESPONSE_WORDS or distinct_word_count <= MINIMAL_RESPONSE_WORDS

def length_rule(task_number: int, word_count: int) -> LengthRule:
    # The rule for writing that is not minimal (see is_minimal_response)
    for lowest, rule in LENGTH_RULES[task_number]:
        if word_count >= lowest:
            return rule
    return LENGTH_RULES[task_number][-1][1]

def apply_length_rule(grade: GeminiGrade, rule: LengthRule) -> GeminiGrade:
    # Lowers or caps the Task Achievement / Task Response band. A band of 0 or 1 is never lowered further by reduce_by,
    # because 0 is kept for writing that was not attempted at all.
    if not rule.applies:
        return grade

    task = grade.criteria.task_response
    band = task.band

    if rule.reduce_by and band > 1:
        band = max(band - rule.reduce_by, 1.0)
    if rule.max_band is not None:
        band = min(band, float(rule.max_band))

    if band == task.band:
        return grade

    criteria = grade.criteria.model_copy(update={"task_response": task.model_copy(update={"band": band})})
    return grade.model_copy(update={"criteria": criteria})

def build_blank_response_grade() -> GeminiGrade:
    # Band 0 is for a task that was not attempted, so there is nothing for Gemini to read
    return _same_grade_for_every_criterion(band=0, comment=BLANK_RESPONSE_COMMENT, summary=BLANK_RESPONSE_SUMMARY)

def build_minimal_response_grade(word_count: int) -> GeminiGrade:
    if word_count <= MINIMAL_RESPONSE_WORDS:
        return _same_grade_for_every_criterion(band=1, comment=SHORT_RESPONSE_COMMENT, summary=SHORT_RESPONSE_SUMMARY)
    return _same_grade_for_every_criterion(band=1, comment=REPEATED_RESPONSE_COMMENT, summary=REPEATED_RESPONSE_SUMMARY)

def describe_length_rule(task_number: int, rule: LengthRule) -> str | None:
    # What Gemini is told about the length penalty, so its feedback matches the band the student will see
    criterion = TASK_CRITERION_NAMES[task_number]

    if not rule.applies:
        return None

    if rule.reduce_by:
        penalty = f"{criterion} will be lowered by {rule.reduce_by} band"
    else:
        penalty = f"{criterion} will be limited to band {rule.max_band} at most"

    text = (f"This response is under the minimum, so after you grade it, {penalty}. Do not lower any band for length "
            f"yourself: grade each criterion on the writing that is there.")
    if rule.check_band_3:
        text += (" Because the response is very short, check lexical_resource and grammatical_range_accuracy against the "
                 "Band 3 descriptors, and award band 3 or lower where they fit.")
    return text

def _same_grade_for_every_criterion(*, band: int, comment: str, summary: str) -> GeminiGrade:
    criterion = GeminiCriterionGrade(annotations=[], comment=comment, band=band)

    return GeminiGrade(
        criteria=GeminiCriteria(
            task_response=criterion,
            coherence_cohesion=criterion,
            lexical_resource=criterion,
            grammatical_range_accuracy=criterion
        ),
        feedback_summary=summary
    )