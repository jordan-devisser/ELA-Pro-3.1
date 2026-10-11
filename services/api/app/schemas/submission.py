"""
The purpose of this file is to define the request and response shapes relevant to beginning a new exam. When the client app requests a new exam, they include the chosen
exam_type (Academic or General) in the request, which is interpreted as a SubmissionBeginRequest object, inside which the requested exam type string gets normalized and
then validated by pydantic.

After a new exam has been initialised by the backend, it will send back a SubmissionBeginResponse that contains all of the data necessary for the frontend to display the
exam to the Student user. Each SubmissionBeginResponse contains two SubmissionTaskResponse objects, one for Task 1 and the other for Task 2. From these objects, the
frontend can grab the instruction for that task and display it to the user.

The frontend can read the exam duration from the SubmissionBeginResponse, as well as the started_at time, in order to calculate and display a timer for the user.

"""

from datetime import datetime
from enum import Enum

from pydantic import BaseModel, Field, field_validator

class ExamType(str, Enum):
    academic = "academic"
    general = "general"

class SubmissionBeginRequest(BaseModel):
    exam_type: ExamType

    @field_validator("exam_type", mode="before")
    @classmethod
    def normalize_exam_type(cls, value):
        if isinstance(value, str):
            return value.strip().lower()
        return value

# This object represents a single Task within the exam / submission
class SubmissionTaskResponse(BaseModel):
    task_id: int
    task_type_id: int
    task_type_name: str
    task_number: int
    instruction: str
    image_url: str | None = None
    min_words: int
    server_saved_at: datetime

class SubmissionBeginResponse(BaseModel):
    submission_id: int
    exam_type: ExamType
    started_at: datetime
    duration_seconds: int = Field(gt=0)
    ends_at: datetime
    task_1: SubmissionTaskResponse
    task_2: SubmissionTaskResponse