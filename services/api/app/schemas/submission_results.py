"""
The purpose of this file is to define the response shapes for a Student's finished exams and their feedback.

- SubmissionSummaryResponse is one row of the Student's exam history (GET /student/me/submissions). It carries the bands
  for each task and each criterion, so the frontend can draw the history table and the score trend chart.
- SubmissionDetailResponse is one exam with its full feedback (GET /student/me/submissions/{submission_id}): the task
  questions, the Student's writing, the feedback summary, each criterion's band and comment, and the annotations.

Each task is either still waiting for a grade, failed to be graded, graded by the AI, or reviewed by a teacher. This is
reported as grading_state, so the frontend can label it however it likes. The exam as a whole also has a grading_state,
which combines its two tasks (for example, 'partially_reviewed' when a teacher has reviewed only one of them).

Bands are always the latest revision for each task, so a teacher's review replaces the AI's grade as soon as it is saved.

Annotation offsets are character positions in response_text. They match JavaScript string positions except where the text
contains characters outside the Basic Multilingual Plane (such as emoji). quoted_text is included so the frontend can check
that its highlight lines up.
"""

from datetime import datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict

from app.schemas.submission import ExamType
from app.schemas.review_requests import ReviewRequestResponse


class TaskGradingState(str, Enum):
    pending = "pending"
    failed = "failed"
    ai_graded = "ai_graded"
    human_reviewed = "human_reviewed"

class SubmissionGradingState(str, Enum):
    pending = "pending"
    failed = "failed"
    ai_graded = "ai_graded"
    partially_reviewed = "partially_reviewed"
    human_reviewed = "human_reviewed"

class ResultsResponseModel(BaseModel):
    # Lets these response models be built straight from the service's dataclasses
    model_config = ConfigDict(from_attributes=True)

# EXAM HISTORY (LIST)

class CriteriaBandsResponse(ResultsResponseModel):
    task_response: float
    coherence_cohesion: float
    lexical_resource: float
    grammatical_range_accuracy: float

class TaskSummaryResponse(ResultsResponseModel):
    response_id: int
    task_id: int
    task_type_id: int
    task_type_name: str
    task_number: int
    word_count: int
    grading_state: TaskGradingState
    overall_band: float | None = None
    criteria: CriteriaBandsResponse | None = None

class SubmissionSummaryResponse(ResultsResponseModel):
    submission_id: int
    exam_type: ExamType | None = None
    started_at: datetime
    submitted_at: datetime
    grading_state: SubmissionGradingState
    overall_band: float | None = None
    task_1: TaskSummaryResponse
    task_2: TaskSummaryResponse

# EXAM FEEDBACK (DETAIL)

class AnnotationResponse(ResultsResponseModel):
    start_offset: int
    end_offset: int
    quoted_text: str
    feedback: str

class CriterionResultResponse(ResultsResponseModel):
    criterion: str
    name: str
    band: float
    comment: str | None = None
    annotations: list[AnnotationResponse]

class ReviewerResponse(ResultsResponseModel):
    user_id: int
    first_name: str
    last_name: str

class TaskResultResponse(ResultsResponseModel):
    revision: int
    grader_type: str
    reviewed_by: ReviewerResponse | None = None
    graded_at: datetime
    overall_band: float
    feedback_summary: str | None = None
    criteria: list[CriterionResultResponse]

class TaskDetailResponse(TaskSummaryResponse):
    instruction: str
    image_url: str | None = None
    min_words: int
    response_text: str
    result: TaskResultResponse | None = None

class SubmissionDetailResponse(ResultsResponseModel):
    submission_id: int
    exam_type: ExamType | None = None
    started_at: datetime
    submitted_at: datetime
    grading_state: SubmissionGradingState
    overall_band: float | None = None
    task_1: TaskDetailResponse
    task_2: TaskDetailResponse
    review_request: ReviewRequestResponse | None = None