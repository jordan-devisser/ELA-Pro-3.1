"""
The purpose of this file is to define the request and response shapes relevant to beginning a new exam. When the client app requests a new exam, they include the chosen
exam_type (Academic or General) in the request, which is interpreted as a SubmissionBeginRequest object, inside which the requested exam type string gets normalized and
then validated by pydantic.

After a new exam has been initialised by the backend, it will send back a SubmissionBeginResponse that contains all of the data necessary for the frontend to display the
exam to the Student user. Each SubmissionBeginResponse contains two SubmissionTaskResponse objects, one for Task 1 and the other for Task 2. From these objects, the
frontend can grab the instruction for that task and display it to the user.

The frontend can read the exam duration from the SubmissionBeginResponse, as well as the started_at time, in order to calculate and display a timer for the user.

---

When the client wants to autosave, they will send a request in the pattern of SubmissionDraftAutosaveRequest, in which they must include the server_saved_at time of the
last update they received from the server. This value is used in a comparison by the server to try and guard against out-of-order requests, to ensure that newer work is
not erased by older, more latent requests.

"""

from datetime import datetime, timezone
from enum import Enum, StrEnum

from pydantic import BaseModel, Field, field_validator, model_validator

ESSAY_MAX_CHARS = 40000

class ExamType(str, Enum):
    academic = "academic"
    general = "general"

class SubmissionFinalizationReason(str, Enum):
    student_submitted = "student_submitted"
    timed_out = "timed_out"

class SubmissionBeginRequest(BaseModel):
    exam_type: ExamType

    @field_validator("exam_type", mode="before")
    @classmethod
    def normalize_exam_type(cls, value):
        if isinstance(value, str):
            return value.strip().lower()
        return value

# This object represents a single Task within the exam / submission
class SubmissionTaskDraftResponse(BaseModel):
    task_id: int
    task_type_id: int
    task_type_name: str
    task_number: int
    instruction: str
    image_url: str | None = None
    min_words: int

    draft_text: str = Field(default="", max_length=ESSAY_MAX_CHARS)
    word_count: int = Field(ge=0)
    server_saved_at: datetime

class SubmissionExamResponse(BaseModel):
    submission_id: int
    exam_type: ExamType | None = None
    started_at: datetime
    duration_seconds: int = Field(gt=0)
    ends_at: datetime
    task_1: SubmissionTaskDraftResponse
    task_2: SubmissionTaskDraftResponse

class SubmissionDraftAutosaveRequest(BaseModel):
    draft_text: str = Field(default="", max_length=ESSAY_MAX_CHARS)
    base_server_saved_at: datetime

    @field_validator("base_server_saved_at")
    @classmethod
    def normalize_base_server_saved_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("base_server_saved_at must include a timezone")
        return value.astimezone(timezone.utc)

class SubmissionDraftAutosaveResponse(BaseModel):
    submission_id: int
    task_id: int
    word_count: int = Field(ge=0)
    server_saved_at: datetime

class SubmissionFinalDraftRequest(BaseModel):
    task_id: int
    draft_text: str = Field(default="", max_length=ESSAY_MAX_CHARS)

class SubmissionSubmitRequest(BaseModel):
    drafts: list[SubmissionFinalDraftRequest] = Field(min_length=2, max_length=2)

    @model_validator(mode="after")
    def validate_unique_task_ids(self):
        task_ids = [draft.task_id for draft in self.drafts]
        if len(task_ids) != len(set(task_ids)):
            raise ValueError("Each submitted draft must have a unique task_id")
        return self

class SubmissionFinalizedTaskResponse(BaseModel):
    task_id: int
    response_id: int
    grading_job_id: int
    word_count: int = Field(ge=0)

class SubmissionFinalizeResponse(BaseModel):
    submission_id: int
    submitted_at: datetime
    finalization_reason: SubmissionFinalizationReason
    responses: list[SubmissionFinalizedTaskResponse]

class SubmissionStatusEnum(StrEnum):
    OPEN = "open"
    SUBMITTED = "submitted"
    ABANDONED = "abandoned"