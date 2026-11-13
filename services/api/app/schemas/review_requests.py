"""
The purpose of this file is to define the request and response shapes for a Student asking a Teacher to review an exam.

When the Student requests a review, they may include an optional comment for each task, which is interpreted as a
ReviewRequestCreateRequest. Comments are trimmed, and a blank comment is stored as no comment at all.

The exam's active review request is returned as a ReviewRequestResponse, both after requesting one and as part of the exam
feedback (GET /student/me/submissions/{submission_id}). Its status is 'pending' until a teacher has reviewed both tasks, then
'completed'. Each task also carries its own status, so the frontend can show progress per task.
"""

from datetime import datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, field_validator

REVIEW_COMMENT_MAX_CHARS = 1000

class ReviewRequestStatus(str, Enum):
    pending = "pending"
    completed = "completed"
    cancelled = "cancelled"

class ReviewRequestCreateRequest(BaseModel):
    task_1_comment: str | None = Field(default=None, max_length=REVIEW_COMMENT_MAX_CHARS)
    task_2_comment: str | None = Field(default=None, max_length=REVIEW_COMMENT_MAX_CHARS)
    # Buy an extra review if the plan's reviews for this month are used up. Ignored while reviews are left.
    buy_extra: bool = False

    @field_validator("task_1_comment", "task_2_comment", mode="before")
    @classmethod
    def blank_to_none(cls, value):
        # Runs before max_length, so the limit applies to the trimmed comment, like the database CHECK
        if isinstance(value, str):
            return value.strip() or None
        return value

class ReviewRequestTaskResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    response_id: int
    task_number: int
    status: ReviewRequestStatus
    student_comment: str | None = None
    closed_at: datetime | None = None

class ReviewRequestResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    submission_id: int
    requested_at: datetime
    status: ReviewRequestStatus
    task_1: ReviewRequestTaskResponse
    task_2: ReviewRequestTaskResponse