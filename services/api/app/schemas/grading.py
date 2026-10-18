"""
The purpose of this file is to define the shape of the JSON that Gemini must return when it grades a piece of writing.

This shape is sent to Gemini as a schema, so Gemini is forced to reply in exactly this structure. The reply is then
validated against these same classes before anything is written to the database. The structure mirrors our results tables:

- GeminiGrade.feedback_summary -> results_overall.feedback_summary
- one GeminiCriterionGrade per criterion -> one results_detail row (band, comment)
- each GeminiAnnotation -> one results_annotations row (quoted_text, feedback)

Two things are deliberately NOT requested from Gemini, because language models are unreliable at them. Both are worked out
in our own code instead:

- The overall band (an average of the four criteria bands, rounded the IELTS way)
- The character positions of each annotation (found by searching for the quote in the student's text)

Field order matters. Gemini writes its reply in the order the fields appear here, so each criterion lists its evidence
(annotations) and reasoning (comment) BEFORE its band. That way the band is based on the analysis, rather than the analysis
being written afterwards to justify a band.
"""

from pydantic import BaseModel, Field, field_validator

# Each criterion is awarded a whole band from 0 to 9, as IELTS examiners do. (The overall band can still be a half band,
# because it is the average of the four criteria. See calculate_overall_band() in app/services/grading.py.)
VALID_BANDS = [float(band) for band in range(10)]

# Maps each criterion field on GeminiCriteria to its pinned id in the results_criteria table.
CRITERIA_IDS = {
    "task_response": 1,
    "coherence_cohesion": 2,
    "lexical_resource": 3,
    "grammatical_range_accuracy": 4
}

MAX_ANNOTATIONS_PER_CRITERION = 4

class GeminiAnnotation(BaseModel):
    quote: str = Field(description="A short passage copied exactly, character for character, from the student's writing.")
    feedback: str = Field(description="Feedback on the quoted passage, addressed to the student.")

    @field_validator("quote", "feedback")
    @classmethod
    def must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be blank")
        return value

class GeminiCriterionGrade(BaseModel):
    annotations: list[GeminiAnnotation] = Field(
        max_length=MAX_ANNOTATIONS_PER_CRITERION,
        description="Specific passages from the student's writing that are evidence for this criterion's band."
    )
    comment: str = Field(description="Detailed feedback for this criterion, addressed to the student.")
    band: float = Field(
        description="The IELTS band for this criterion, as a whole band from 0 to 9.",
        json_schema_extra={"enum": VALID_BANDS}
    )

    @field_validator("comment")
    @classmethod
    def must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be blank")
        return value

    @field_validator("band")
    @classmethod
    def must_be_valid_band(cls, value: float) -> float:
        if value not in VALID_BANDS:
            raise ValueError("must be a whole band from 0 to 9")
        return value

class GeminiCriteria(BaseModel):
    task_response: GeminiCriterionGrade
    coherence_cohesion: GeminiCriterionGrade
    lexical_resource: GeminiCriterionGrade
    grammatical_range_accuracy: GeminiCriterionGrade

class GeminiGrade(BaseModel):
    criteria: GeminiCriteria
    feedback_summary: str = Field(description="A short overall summary of the feedback, addressed to the student.")

    @field_validator("feedback_summary")
    @classmethod
    def must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be blank")
        return value