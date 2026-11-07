"""
The purpose of this file is to define the request and response shapes for the Teacher's side of the app: viewing every
Student's finished exams, working through the review request queue, and saving a review.

Viewing exams
- TeacherSubmissionSummaryResponse is one row of the all-students exam list (GET /teacher/submissions). It is the same row a
  Student sees in their own history, plus who the Student is and the exam's review request status (if a review was requested).
- TeacherSubmissionDetailResponse is one exam with its full feedback (GET /teacher/submissions/{submission_id}). It is the same
  as the Student's feedback screen, plus who the Student is, and a review request that also says which teacher has each task.

- TeacherListItemResponse is one active teacher (GET /teacher/teachers), with how many exams are waiting in their queue, for
  choosing who to reassign a request to.

Review requests
- TeacherReviewRequestResponse is one exam's review request (GET /teacher/review-requests). Like the Student's version, its
  status is 'pending' until both tasks have been reviewed, then 'completed'. assigned_to is the teacher who has the pending
  work, and is null once the request is completed. Each task also says which teacher it is assigned to (for a completed task,
  that is the teacher who reviewed it).
- ReviewRequestReassignRequest moves a request to another teacher's queue.

Saving a review
- TeacherReviewSubmitRequest is a teacher's grade for one task: a feedback summary, and a band, comment and annotations for each
  criterion. It mirrors the AI's grade (see schemas/grading.py), so a teacher who agrees with the AI can send its grade back
  unchanged. Each annotation is a quote copied from the Student's writing, which the backend finds in the text, just as it does
  for the AI. Text fields are trimmed, and must not be blank. No criterion's band may be lower than the task's current band.
"""

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.schemas.review_requests import ReviewRequestStatus
from app.schemas.submission import ExamType
from app.schemas.submission_results import SubmissionDetailResponse, SubmissionSummaryResponse
from app.schemas.grading import MAX_ANNOTATIONS_PER_CRITERION


FEEDBACK_SUMMARY_MAX_CHARS = 5000
CRITERION_COMMENT_MAX_CHARS = 5000
ANNOTATION_QUOTE_MAX_CHARS = 1000
ANNOTATION_FEEDBACK_MAX_CHARS = 2000
MAX_TEACHER_ANNOTATIONS_PER_CRITERION = MAX_ANNOTATIONS_PER_CRITERION

def _required_text(max_length: int):
    return Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=max_length)]

class TeacherResponseModel(BaseModel):
    # Lets these response models be built straight from the service's dataclasses
    model_config = ConfigDict(from_attributes=True)

class UserSummaryResponse(TeacherResponseModel):
    user_id: int
    first_name: str
    last_name: str
    email: str

# TEACHERS

class TeacherListItemResponse(TeacherResponseModel):
    user_id: int
    first_name: str
    last_name: str
    email: str
    pending_review_requests: int

# REVIEW REQUESTS

class TeacherReviewRequestTaskResponse(TeacherResponseModel):
    request_id: int
    response_id: int
    task_number: int
    task_type_name: str
    status: ReviewRequestStatus
    student_comment: str | None = None
    assigned_to: UserSummaryResponse
    closed_at: datetime | None = None
    result_id: int | None = None

class TeacherReviewRequestResponse(TeacherResponseModel):
    submission_id: int
    student: UserSummaryResponse
    exam_type: ExamType | None = None
    submitted_at: datetime
    requested_at: datetime
    status: ReviewRequestStatus
    assigned_to: UserSummaryResponse | None = None
    task_1: TeacherReviewRequestTaskResponse
    task_2: TeacherReviewRequestTaskResponse

class ReviewRequestReassignRequest(BaseModel):
    teacher_id: int = Field(ge=1)

# VIEWING EXAMS

class TeacherSubmissionSummaryResponse(SubmissionSummaryResponse):
    student: UserSummaryResponse
    review_request_status: ReviewRequestStatus | None = None

class TeacherSubmissionDetailResponse(SubmissionDetailResponse):
    student: UserSummaryResponse
    review_request: TeacherReviewRequestResponse | None = None

# SAVING A REVIEW

class TeacherAnnotationRequest(BaseModel):
    quote: _required_text(ANNOTATION_QUOTE_MAX_CHARS)
    feedback: _required_text(ANNOTATION_FEEDBACK_MAX_CHARS)

class TeacherCriterionReviewRequest(BaseModel):
    # Whole bands only, the same as the AI's criteria bands. A value like 6.5 is rejected.
    band: int = Field(ge=0, le=9)
    comment: _required_text(CRITERION_COMMENT_MAX_CHARS)
    annotations: list[TeacherAnnotationRequest] = Field(default_factory=list, max_length=MAX_TEACHER_ANNOTATIONS_PER_CRITERION)

class TeacherReviewCriteriaRequest(BaseModel):
    task_response: TeacherCriterionReviewRequest
    coherence_cohesion: TeacherCriterionReviewRequest
    lexical_resource: TeacherCriterionReviewRequest
    grammatical_range_accuracy: TeacherCriterionReviewRequest

class TeacherReviewSubmitRequest(BaseModel):
    feedback_summary: _required_text(FEEDBACK_SUMMARY_MAX_CHARS)
    criteria: TeacherReviewCriteriaRequest

class TeacherReviewSubmitResponse(TeacherResponseModel):
    submission_id: int
    task_number: int
    response_id: int
    result_id: int
    revision: int
    overall_band: float
    review_request: TeacherReviewRequestResponse