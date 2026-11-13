"""
The purpose of this file is to define the response shape for the admin activity feed (GET /admin/activity).

The database writes a row to audit_log whenever an audited table changes (see migrations 0001 and 0008). The activity feed turns
each row into one item an admin can read, such as "Sam Student submitted exam #123".

- ActivityItemResponse is one change. message is the readable sentence. event is a fixed code for the kind of change (for
  icons and filters on the frontend). actor is who made the change, or null for the system (background workers). subject is
  the user the change is about, such as the student whose exam it is. table, action and record_id say which row changed, so
  the frontend can link to it. changed_fields lists the columns an update changed.
"""

from datetime import datetime, timezone
from enum import StrEnum

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator
)


class AuditedTable(StrEnum):
    USERS = "users"
    SUBSCRIPTIONS = "subscriptions"
    SUBSCRIPTION_PLANS = "subscription_plans"
    TASKS = "tasks"
    SUBMISSIONS = "submissions"
    REVIEW_REQUESTS = "review_requests"
    RESULTS_OVERALL = "results_overall"
    EXTRA_REVIEW_PURCHASES = "extra_review_purchases"


class AuditAction(StrEnum):
    INSERT = "insert"
    UPDATE = "update"
    DELETE = "delete"


class ActivityEvent(StrEnum):
    # users
    USER_SIGNED_UP = "user.signed_up"
    USER_CREATED = "user.created"
    USER_DEACTIVATED = "user.deactivated"
    USER_REACTIVATED = "user.reactivated"
    USER_ROLE_CHANGED = "user.role_changed"
    USER_UPDATED = "user.updated"
    USER_DELETED = "user.deleted"
    # subscriptions
    SUBSCRIPTION_STARTED = "subscription.started"
    SUBSCRIPTION_RENEWED = "subscription.renewed"
    SUBSCRIPTION_CANCELLED = "subscription.cancelled"
    SUBSCRIPTION_CHANGE_SCHEDULED = "subscription.change_scheduled"
    SUBSCRIPTION_RESUMED = "subscription.resumed"
    SUBSCRIPTION_ENDED = "subscription.ended"
    SUBSCRIPTION_UPDATED = "subscription.updated"
    SUBSCRIPTION_DELETED = "subscription.deleted"
    # subscription_plans
    PLAN_CREATED = "plan.created"
    PLAN_DEACTIVATED = "plan.deactivated"
    PLAN_REACTIVATED = "plan.reactivated"
    PLAN_UPDATED = "plan.updated"
    PLAN_DELETED = "plan.deleted"
    # tasks
    TASK_CREATED = "task.created"
    TASK_DEACTIVATED = "task.deactivated"
    TASK_REACTIVATED = "task.reactivated"
    TASK_UPDATED = "task.updated"
    TASK_DELETED = "task.deleted"
    # submissions
    EXAM_STARTED = "exam.started"
    EXAM_SUBMITTED = "exam.submitted"
    EXAM_AUTO_SUBMITTED = "exam.auto_submitted"
    EXAM_ABANDONED = "exam.abandoned"
    EXAM_UPDATED = "exam.updated"
    EXAM_DELETED = "exam.deleted"
    # review_requests
    REVIEW_REQUESTED = "review.requested"
    REVIEW_REASSIGNED = "review.reassigned"
    REVIEW_COMPLETED = "review.completed"
    REVIEW_CANCELLED = "review.cancelled"
    REVIEW_UPDATED = "review.updated"
    REVIEW_DELETED = "review.deleted"
    # results_overall
    RESULT_AI_GRADED = "result.ai_graded"
    RESULT_TEACHER_GRADED = "result.teacher_graded"
    RESULT_UPDATED = "result.updated"
    RESULT_DELETED = "result.deleted"
    # extra_review_purchases
    EXTRA_REVIEW_PURCHASED = "extra_review.purchased"
    EXTRA_REVIEW_UPDATED = "extra_review.updated"
    EXTRA_REVIEW_DELETED = "extra_review.deleted"

class ActivityFilterParams(BaseModel):
    # Filters shared by the activity feed and PDF reports

    model_config = ConfigDict(extra="forbid")

    table: AuditedTable | None = Field(
        default=None,
        description="Only changes to this table"
    )
    actor_id: int | None = Field(
        default=None,
        ge=1,
        description="Only changes made by this user"
    )
    since: datetime | None = Field(
        default=None,
        description="Only changes at or after this time"
    )
    until: datetime | None = Field(
        default=None,
        description="Only changes before this time"
    )
    include_system: bool = Field(
        default=False,
        description="Include changes made by background workers"
    )

    @field_validator("since", "until")
    @classmethod
    def require_timezone(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None

        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Timestamps must include a timezone")

        return value.astimezone(timezone.utc)

    @model_validator(mode="after")
    def validate_period(self) -> "ActivityFilterParams":
        if (
            self.since is not None
            and self.until is not None
            and self.since >= self.until
        ):
            raise ValueError("Since must be before until")

        return self

class ActivityListParams(ActivityFilterParams):
    # Feed-only parameters, including pagination

    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0)

class ActivityResponseModel(BaseModel):
    # Lets these response models be built straight from the service's dataclasses
    model_config = ConfigDict(from_attributes=True)


class ActivityUserResponse(ActivityResponseModel):
    user_id: int
    first_name: str
    last_name: str
    email: str


class ActivityItemResponse(ActivityResponseModel):
    id: int
    logged_at: datetime
    event: ActivityEvent
    message: str
    actor: ActivityUserResponse | None
    subject: ActivityUserResponse | None
    table: AuditedTable
    action: AuditAction
    record_id: int
    changed_fields: list[str]