"""
The purpose of this file is to turn the audit log into an activity feed an admin can read.

The database writes a row to audit_log whenever an audited table changes, holding the row before (old_data) and after (new_data)
the change, and who made it (logged_by, null for background workers). This service reads a page of those rows and describes each
one in a sentence, such as "Sam Student submitted exam #123" or "Jill Teacher reassigned the review of Task 1 of Sam Student's
exam #123 from Tom Teacher to Grace Teacher".

How it works
- One query loads the page of audit rows, newest first.
- The rows only hold ids, so a few batch queries then load the names they need: users, plans, and which exam, student and task
  number each essay (submission_responses row) belongs to.
- Each table has a describe function that works out what kind of change the row is (an event) and writes the sentence. A change
  it has no specific sentence for still gets a general one ("... updated Sam Student's details (timezone)"), so nothing is left
  out of the feed.

System changes
Changes made by background workers (monthly renewals, AI grading, exams submitted when time runs out) have no user. They are left
out unless include_system is set, so the default feed is what people did. A new Student's sign-up is the exception: the account is
created before the request knows who is signed in, so it has no user, but it is shown, with the new Student as the actor.
"""

import logging
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, or_, select, tuple_, func
from sqlalchemy.orm import Session

from app.models.tables import (
    AuditLog,
    SubmissionResponses,
    Submissions,
    SubscriptionPlans,
    Subscriptions,
    Tasks,
    TaskTypes,
    Users,
)
from app.schemas.admin_activity import ActivityEvent as Event, AuditAction, AuditedTable
from app.schemas.me import SubscriptionStatusEnum, UserRoleEnum
from app.services.subscriptions import FREE_PLAN_NAME


logger = logging.getLogger(__name__)

# Columns that change on every edit and say nothing about what was edited
BOOKKEEPING_FIELDS = {"created_at", "created_by", "updated_at", "updated_by"}

# Audit payloads retain the column names that existed when they were written.
# Migration 0007 renamed these subscription fields, so reports spanning that
# migration need a current-schema view of legacy payloads.
LEGACY_SUBSCRIPTION_FIELDS = {
    "started_at": "start_date",
    "ended_at": "end_date",
}

FIELD_LABELS = {
    "role_id": "role",
    "status_id": "status",
    "plan_id": "plan",
    "task_type_id": "task type",
    "assigned_to": "assigned teacher",
    "user_id": "user",
    "graded_by": "grader",
    "response_id": "essay",
    "result_id": "result",
    "image_url": "image",
    "prompt_embedding": "search embedding",
    "is_active": "active",
}

ROLE_LABELS = {
    UserRoleEnum.STUDENT: "student",
    UserRoleEnum.TEACHER: "teacher",
    UserRoleEnum.ADMIN: "administrator",
}

BILLING_INTERVAL_LABELS = {"month": "monthly", "year": "annual"}

MONEY_FIELDS = {"price", "extra_review_price"}
LIMIT_FIELDS = {"submissions_per_month", "reviews_per_month", "submission_history_limit", "submission_history_months"}


@dataclass(frozen=True)
class ActivityUser:
    user_id: int
    first_name: str
    last_name: str
    email: str

    @property
    def name(self) -> str:
        return f"{self.first_name} {self.last_name}"


@dataclass(frozen=True)
class ActivityItem:
    id: int
    logged_at: datetime
    event: Event
    message: str
    actor: ActivityUser | None
    subject: ActivityUser | None
    table: AuditedTable
    action: AuditAction
    record_id: int
    changed_fields: list[str]

@dataclass(frozen=True)
class ActivityFilters:
    table: AuditedTable | None = None
    actor_id: int | None = None
    since: datetime | None = None
    until: datetime | None = None
    include_system: bool = False

@dataclass(frozen=True)
class EssayInfo:
    """Which exam, Student and task an essay (submission_responses row) belongs to."""
    submission_id: int
    student_id: int
    task_number: int


@dataclass(frozen=True)
class PlanInfo:
    name: str
    billing_interval: str


@dataclass
class Lookups:
    users: dict[int, ActivityUser]
    plans: dict[int, PlanInfo]
    essays: dict[int, EssayInfo]
    task_types: dict[int, str]
    # For a term the renewal worker started: the plan of the term it follows, by the new term's subscription id
    previous_plans: dict[int, int] = field(default_factory=dict)

    def user(self, user_id: int | None) -> ActivityUser | None:
        return None if user_id is None else self.users.get(user_id)

    def name(self, user_id: int | None) -> str:
        if user_id is None:
            return "nobody"
        user = self.users.get(user_id)
        return user.name if user else f"user #{user_id}"


def _normalize_audit_data(
        table_name: str,
        data: dict[str, Any] | None
) -> dict[str, Any]:
    normalized = dict(data or {})

    if table_name == AuditedTable.SUBSCRIPTIONS:
        for legacy_name, current_name in LEGACY_SUBSCRIPTION_FIELDS.items():
            if current_name not in normalized and legacy_name in normalized:
                normalized[current_name] = normalized.pop(legacy_name)

    return normalized


# LIST

def list_activity(
        db: Session,
        *,
        limit: int = 50,
        offset: int = 0,
        table: AuditedTable | None = None,
        actor_id: int | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
        include_system: bool = False
) -> list[ActivityItem]:
    filters = ActivityFilters(
        table=table,
        actor_id=actor_id,
        since=since,
        until=until,
        include_system=include_system
    )

    statement = (
        select(AuditLog)
        .where(*activity_filter_clauses(filters))
        .order_by(
            AuditLog.logged_at.desc(),
            AuditLog.id.desc()
        )
        .limit(limit)
        .offset(offset)
    )

    entries = db.scalars(statement).all()
    lookups = _load_lookups(db, entries)

    return [describe_entry(entry, lookups) for entry in entries]


def _load_lookups(db: Session, entries) -> Lookups:
    user_ids: set[int] = set()
    plan_ids: set[int] = set()
    essay_ids: set[int] = set()
    renewals: dict[tuple[int, datetime], int] = {}  # (user, start_date) -> new term's subscription id
    needs_task_types = False

    for entry in entries:
        if entry.logged_by is not None:
            user_ids.add(entry.logged_by)

        for raw_data in (entry.old_data, entry.new_data):
            if not raw_data:
                continue
            data = _normalize_audit_data(entry.table_name, raw_data)
            match entry.table_name:
                case AuditedTable.SUBMISSIONS:
                    user_ids.add(data["user_id"])
                case AuditedTable.SUBSCRIPTIONS:
                    user_ids.add(data["user_id"])
                    plan_ids.add(data["plan_id"])
                    if data.get("scheduled_plan_id") is not None:
                        plan_ids.add(data["scheduled_plan_id"])
                    if entry.action == AuditAction.INSERT and entry.logged_by is None:
                        try:
                            renewal_start = datetime.fromisoformat(data["start_date"])
                        except (KeyError, TypeError, ValueError):
                            logger.warning(
                                "Subscription audit entry has no valid start date",
                                extra={"audit_log_id": entry.id},
                            )
                        else:
                            renewals[(data["user_id"], renewal_start)] = entry.record_id
                case AuditedTable.REVIEW_REQUESTS:
                    essay_ids.add(data["response_id"])
                    if data.get("assigned_to") is not None:
                        user_ids.add(data["assigned_to"])
                case AuditedTable.RESULTS_OVERALL:
                    essay_ids.add(data["response_id"])
                    if data.get("graded_by") is not None:
                        user_ids.add(data["graded_by"])
                case AuditedTable.USERS:
                    user_ids.add(entry.record_id)
                case AuditedTable.TASKS:
                    needs_task_types = True
                case AuditedTable.EXTRA_REVIEW_PURCHASES:
                    user_ids.add(data["user_id"])

    essays: dict[int, EssayInfo] = {}
    if essay_ids:
        rows = db.execute(
            select(SubmissionResponses.id, Submissions.id, Submissions.user_id, TaskTypes.task_number)
            .join(Submissions, Submissions.id == SubmissionResponses.submission_id)
            .join(Tasks, Tasks.id == SubmissionResponses.task_id)
            .join(TaskTypes, TaskTypes.id == Tasks.task_type_id)
            .where(SubmissionResponses.id.in_(essay_ids))
        ).all()
        essays = {essay_id: EssayInfo(submission_id, student_id, task_number)
                  for essay_id, submission_id, student_id, task_number in rows}
        user_ids.update(info.student_id for info in essays.values())

    previous_plans: dict[int, int] = {}
    if renewals:
        # The term a renewal follows ends exactly when the new one starts
        rows = db.execute(
            select(Subscriptions.user_id, Subscriptions.end_date, Subscriptions.plan_id)
            .where(tuple_(Subscriptions.user_id, Subscriptions.end_date).in_(list(renewals)))
        ).all()
        previous_plans = {renewals[(user_id, end_date)]: plan_id for user_id, end_date, plan_id in rows
                          if (user_id, end_date) in renewals}
        plan_ids.update(previous_plans.values())

    users: dict[int, ActivityUser] = {}
    if user_ids:
        rows = db.execute(
            select(Users.id, Users.first_name, Users.last_name, Users.email).where(Users.id.in_(user_ids))
        ).all()
        users = {row[0]: ActivityUser(*row) for row in rows}

    plans: dict[int, PlanInfo] = {}
    if plan_ids:
        rows = db.execute(
            select(SubscriptionPlans.id, SubscriptionPlans.name, SubscriptionPlans.billing_interval)
            .where(SubscriptionPlans.id.in_(plan_ids))
        ).all()
        plans = {plan_id: PlanInfo(name, interval) for plan_id, name, interval in rows}

    task_types: dict[int, str] = {}
    if needs_task_types:
        task_types = dict(db.execute(select(TaskTypes.id, TaskTypes.name)).all())

    return Lookups(users=users, plans=plans, essays=essays, task_types=task_types, previous_plans=previous_plans)

def activity_filter_clauses(filters: ActivityFilters) -> tuple:
    clauses = [
        AuditLog.table_name.in_([table.value for table in AuditedTable])
    ]

    if filters.table is not None:
        clauses.append(AuditLog.table_name == filters.table.value)

    if filters.actor_id is not None:
        clauses.append(AuditLog.logged_by == filters.actor_id)

    if filters.since is not None:
        clauses.append(AuditLog.logged_at >= filters.since)

    if filters.until is not None:
        clauses.append(AuditLog.logged_at < filters.until)

    if not filters.include_system:
        clauses.append(
            or_(
                AuditLog.logged_by.is_not(None),
                and_(
                    AuditLog.table_name == AuditedTable.USERS.value,
                    AuditLog.action == AuditAction.INSERT.value
                )
            )
        )

    return tuple(clauses)

def count_activity(
        db: Session,
        filters: ActivityFilters
) -> int:
    statement = (
        select(func.count(AuditLog.id))
        .where(*activity_filter_clauses(filters))
    )
    return db.scalar(statement) or 0

def iter_activity(
        db: Session,
        filters: ActivityFilters,
        *,
        batch_size: int = 2000
) -> Iterator[ActivityItem]:
    # Iterate through all matching events without loading entire audit history into memory
    # Keyset pagination used because OFFSET becomes expensive when the audit table is large

    if batch_size < 1:
        raise ValueError("Batch size must be positive")

    cursor_logged_at: datetime | None = None
    cursor_id: int | None = None

    while True:
        statement = (
            select(AuditLog)
            .where(*activity_filter_clauses(filters))
            .order_by(
                AuditLog.logged_at.desc(),
                AuditLog.id.desc()
            )
            .limit(batch_size)
        )

        if cursor_logged_at is not None and cursor_id is not None:
            statement = statement.where(
                or_(
                    AuditLog.logged_at < cursor_logged_at,
                    and_(
                        AuditLog.logged_at == cursor_logged_at,
                        AuditLog.id < cursor_id
                    )
                )
            )

        entries = list(db.scalars(statement).all())
        if not entries:
            return

        lookups = _load_lookups(db, entries)

        for entry in entries:
            yield describe_entry(entry, lookups)

        last_entry = entries[-1]
        cursor_logged_at = last_entry.logged_at
        cursor_id = last_entry.id

# DESCRIBE ONE ROW

class _Entry:
    """One audit row plus the helpers the describe functions share."""

    def __init__(self, entry: AuditLog, lookups: Lookups):
        self.entry = entry
        self.lookups = lookups
        self.action = AuditAction(entry.action)
        self.old = _normalize_audit_data(entry.table_name, entry.old_data)
        self.new = _normalize_audit_data(entry.table_name, entry.new_data)
        self.data = self.new or self.old
        self.actor = lookups.user(entry.logged_by)
        self.actor_id = entry.logged_by
        self.changed = (
            _changed_fields(self.old, self.new)
            if self.action is AuditAction.UPDATE
            else []
        )

    @property
    def actor_name(self) -> str:
        return self.lookups.name(self.actor_id) if self.actor_id is not None else "System"

    def is_actor(self, user_id: int | None) -> bool:
        return self.actor_id is not None and self.actor_id == user_id

    def whose(self, user_id: int) -> str:
        """'their' when the actor is that user, otherwise "Sam Student's"."""
        return "their" if self.is_actor(user_id) else f"{self.lookups.name(user_id)}'s"

    def exam(self, submission_id: int, student_id: int) -> str:
        """'exam #123' when the actor is the exam's Student, otherwise "Sam Student's exam #123"."""
        if self.is_actor(student_id):
            return f"exam #{submission_id}"
        return f"{self.lookups.name(student_id)}'s exam #{submission_id}"

    def essay(self, essay_id: int) -> tuple[str, int | None]:
        """'Task 1 of Sam Student's exam #123', and the Student's id."""
        info = self.lookups.essays.get(essay_id)
        if info is None:
            return f"essay #{essay_id}", None
        return f"Task {info.task_number} of {self.exam(info.submission_id, info.student_id)}", info.student_id

    def status_change(self, field: str = "status") -> tuple[Any, Any] | None:
        if field not in self.changed:
            return None
        return self.old.get(field), self.new.get(field)

    def fields_text(self) -> str:
        return ", ".join(FIELD_LABELS.get(field, field.replace("_", " ")) for field in self.changed)


def describe_entry(entry: AuditLog, lookups: Lookups) -> ActivityItem:
    e = _Entry(entry, lookups)
    table = AuditedTable(entry.table_name)
    event, message, subject_id = DESCRIBERS[table](e)

    actor = e.actor
    if event is Event.USER_SIGNED_UP:
        # A sign-up has no user (see the module docstring), so the new Student is shown as the actor
        actor = lookups.user(entry.record_id)

    return ActivityItem(
        id=entry.id,
        logged_at=entry.logged_at,
        event=event,
        message=message,
        actor=actor,
        subject=lookups.user(subject_id),
        table=table,
        action=e.action,
        record_id=entry.record_id,
        changed_fields=e.changed,
    )


def _changed_fields(old: dict[str, Any], new: dict[str, Any]) -> list[str]:
    return [field for field in new if field not in BOOKKEEPING_FIELDS and old.get(field) != new.get(field)]


# USERS

def _describe_user(e: _Entry) -> tuple[Event, str, int]:
    user_id = e.entry.record_id
    name = f"{e.data['first_name']} {e.data['last_name']}"

    if e.action is AuditAction.INSERT:
        role = _role_label(e.data["role_id"])
        if e.actor_id is None:
            return Event.USER_SIGNED_UP, f"{name} signed up as {_a(role)}", user_id
        return Event.USER_CREATED, f"{e.actor_name} added {name} as {_a(role)}", user_id

    if e.action is AuditAction.DELETE:
        return Event.USER_DELETED, f"{e.actor_name} deleted {name}'s account", user_id

    whose = "their" if e.is_actor(user_id) else f"{name}'s"
    clauses: list[tuple[Event, str]] = []

    if active := e.status_change("is_active"):
        if active[1]:
            clauses.append((Event.USER_REACTIVATED, f"reactivated {whose} account"))
        else:
            clauses.append((Event.USER_DEACTIVATED, f"deactivated {whose} account"))

    if role := e.status_change("role_id"):
        clauses.append((Event.USER_ROLE_CHANGED,
                        f"changed {whose} role from {_role_label(role[0])} to {_role_label(role[1])}"))

    other = [field for field in e.changed if field not in ("is_active", "role_id")]
    if other or not clauses:
        labels = ", ".join(FIELD_LABELS.get(field, field.replace("_", " ")) for field in other)
        clauses.append((Event.USER_UPDATED, f"updated {whose} details" + (f" ({labels})" if labels else "")))

    # Name the user once: "deactivated Sam Student's account and changed their role ..."
    text = " and ".join(
        clause if i == 0 else clause.replace(f"{name}'s", "their")
        for i, (_, clause) in enumerate(clauses)
    )
    return clauses[0][0], f"{e.actor_name} {text}", user_id


def _role_label(role_id: int) -> str:
    try:
        return ROLE_LABELS[UserRoleEnum.from_database_id(role_id)]
    except ValueError:
        return f"role #{role_id}"


def _a(word: str) -> str:
    return f"an {word}" if word[0] in "aeiou" else f"a {word}"


# SUBSCRIPTIONS

def _describe_subscription(e: _Entry) -> tuple[Event, str, int]:
    owner_id = e.data["user_id"]
    owner = e.lookups.name(owner_id)
    plan = _plan_label(e.lookups.plans.get(e.data["plan_id"]), e.data["plan_id"])
    is_free = (info := e.lookups.plans.get(e.data["plan_id"])) is not None and info.name == FREE_PLAN_NAME

    if e.action is AuditAction.INSERT:
        if e.actor_id is None:
            # Started by the renewal worker when the previous term ended
            previous_id = e.lookups.previous_plans.get(e.entry.record_id, e.data["plan_id"])
            if previous_id == e.data["plan_id"]:
                return Event.SUBSCRIPTION_RENEWED, f"{owner}'s {plan} subscription renewed", owner_id
            if is_free:
                return Event.SUBSCRIPTION_STARTED, f"{owner} moved to the Free plan", owner_id
            previous = _plan_label(e.lookups.plans.get(previous_id), previous_id)
            return Event.SUBSCRIPTION_STARTED, f"{owner} moved from {previous} to {plan}", owner_id        
        if e.is_actor(owner_id):
            text = f"{owner} started on the Free plan" if is_free else f"{owner} subscribed to {plan}"
        else:
            text = (f"{e.actor_name} put {owner} on the Free plan" if is_free
                    else f"{e.actor_name} subscribed {owner} to {plan}")
        return Event.SUBSCRIPTION_STARTED, text, owner_id

    whose = e.whose(owner_id)

    if e.action is AuditAction.DELETE:
        return Event.SUBSCRIPTION_DELETED, f"{e.actor_name} deleted {whose} {plan} subscription", owner_id

    if status := e.status_change("status_id"):
        new_status = _subscription_status(status[1])
        if new_status in (SubscriptionStatusEnum.CANCELLED, SubscriptionStatusEnum.EXPIRED):
            if e.actor_id is None:
                # The renewal worker ending a term that reached its end_date (or one held by an ineligible user)
                return Event.SUBSCRIPTION_ENDED, f"{owner}'s {plan} term ended", owner_id
            # Ended straight away: replaced by an upgrade, or the account was deactivated
            what = "Free plan" if is_free else f"{plan} subscription"
            return Event.SUBSCRIPTION_ENDED, f"{e.actor_name} ended {whose} {what}", owner_id

    # Changes that take effect at the end of the term
    if "cancelled_at" in e.changed and e.new.get("cancelled_at") is not None:
        return (Event.SUBSCRIPTION_CANCELLED,
                f"{e.actor_name} cancelled {whose} {plan} subscription (ends {_date(e.new['end_date'])})", owner_id)

    if "scheduled_plan_id" in e.changed and e.new.get("scheduled_plan_id") is not None:
        scheduled = _plan_label(e.lookups.plans.get(e.new["scheduled_plan_id"]), e.new["scheduled_plan_id"])
        return (Event.SUBSCRIPTION_CHANGE_SCHEDULED,
                f"{e.actor_name} scheduled {whose} move from {plan} to {scheduled} on {_date(e.new['end_date'])}",
                owner_id)

    if "cancelled_at" in e.changed or "scheduled_plan_id" in e.changed:
        return Event.SUBSCRIPTION_RESUMED, f"{e.actor_name} resumed {whose} {plan} subscription", owner_id

    if plan_change := e.status_change("plan_id"):
        old_plan = _plan_label(e.lookups.plans.get(plan_change[0]), plan_change[0])
        return (Event.SUBSCRIPTION_UPDATED,
                f"{e.actor_name} moved {whose} subscription from {old_plan} to {plan}", owner_id)

    return Event.SUBSCRIPTION_UPDATED, f"{e.actor_name} updated {whose} {plan} subscription ({e.fields_text()})", owner_id


def _date(value: str) -> str:
    moment = datetime.fromisoformat(value)
    return f"{moment.day} {moment:%b %Y}"


def _subscription_status(status_id: int) -> SubscriptionStatusEnum | None:
    try:
        return SubscriptionStatusEnum.from_database_id(status_id)
    except ValueError:
        return None


def _plan_label(plan: PlanInfo | None, plan_id: int) -> str:
    if plan is None:
        return f"plan #{plan_id}"
    if plan.name == FREE_PLAN_NAME:
        return plan.name
    interval = BILLING_INTERVAL_LABELS.get(plan.billing_interval, plan.billing_interval)
    return f"{plan.name} ({interval})"


# SUBSCRIPTION PLANS

def _describe_plan(e: _Entry) -> tuple[Event, str, None]:
    label = _plan_label(PlanInfo(e.data["name"], e.data["billing_interval"]), e.entry.record_id)

    if e.action is AuditAction.INSERT:
        price = _format_plan_value("price", e.data["price"])
        return Event.PLAN_CREATED, f"{e.actor_name} added the {label} plan at {price}", None

    if e.action is AuditAction.DELETE:
        return Event.PLAN_DELETED, f"{e.actor_name} deleted the {label} plan", None

    old_label = _plan_label(PlanInfo(e.old["name"], e.old["billing_interval"]), e.entry.record_id)

    if e.changed == ["is_active"]:
        if e.new["is_active"]:
            return Event.PLAN_REACTIVATED, f"{e.actor_name} reactivated the {old_label} plan", None
        return Event.PLAN_DEACTIVATED, f"{e.actor_name} deactivated the {old_label} plan", None

    changes = ", ".join(
        f"{FIELD_LABELS.get(field, field.replace('_', ' '))} "
        f"{_format_plan_value(field, e.old.get(field))} → {_format_plan_value(field, e.new.get(field))}"
        for field in e.changed
    )
    return Event.PLAN_UPDATED, f"{e.actor_name} updated the {old_label} plan: {changes}", None


def _format_plan_value(field: str, value: Any) -> str:
    if field in MONEY_FIELDS:
        return "none" if value is None else f"${Decimal(str(value)):.2f}"
    if field in LIMIT_FIELDS:
        return "unlimited" if value is None else str(value)
    if isinstance(value, bool):
        return "yes" if value else "no"
    return "none" if value is None else str(value)


# TASKS

def _describe_task(e: _Entry) -> tuple[Event, str, None]:
    task_type = e.lookups.task_types.get(e.data["task_type_id"], "Task")
    label = f"{task_type} prompt #{e.entry.record_id}"

    if e.action is AuditAction.INSERT:
        return Event.TASK_CREATED, f"{e.actor_name} added {label}", None

    if e.action is AuditAction.DELETE:
        return Event.TASK_DELETED, f"{e.actor_name} deleted {label}", None

    if e.changed == ["is_active"]:
        if e.new["is_active"]:
            return Event.TASK_REACTIVATED, f"{e.actor_name} reactivated {label}", None
        return Event.TASK_DEACTIVATED, f"{e.actor_name} deactivated {label}", None

    return Event.TASK_UPDATED, f"{e.actor_name} updated {label} ({e.fields_text()})", None


# SUBMISSIONS (EXAMS)

def _describe_submission(e: _Entry) -> tuple[Event, str, int]:
    student_id = e.data["user_id"]
    submission_id = e.entry.record_id
    exam = e.exam(submission_id, student_id)

    if e.action is AuditAction.INSERT:
        if e.is_actor(student_id):
            return Event.EXAM_STARTED, f"{e.actor_name} started {exam}", student_id
        return (Event.EXAM_STARTED,
                f"{e.actor_name} started exam #{submission_id} for {e.lookups.name(student_id)}", student_id)

    if e.action is AuditAction.DELETE:
        return Event.EXAM_DELETED, f"{e.actor_name} deleted {exam}", student_id

    if status := e.status_change():
        if status[1] == "submitted":
            if e.actor_id is None:
                return (Event.EXAM_AUTO_SUBMITTED,
                        f"{exam[0].upper()}{exam[1:]} was submitted automatically when time ran out", student_id)
            return Event.EXAM_SUBMITTED, f"{e.actor_name} submitted {exam}", student_id
        if status[1] == "abandoned":
            if e.actor_id is None:
                return Event.EXAM_ABANDONED, f"{exam[0].upper()}{exam[1:]} was abandoned", student_id
            return Event.EXAM_ABANDONED, f"{e.actor_name} abandoned {exam}", student_id

    return Event.EXAM_UPDATED, f"{e.actor_name} updated {exam} ({e.fields_text()})", student_id


# REVIEW REQUESTS
# A review request is one row per task, so requesting a review of an exam logs two rows: Task 1 and Task 2.

def _describe_review_request(e: _Entry) -> tuple[Event, str, int | None]:
    target, student_id = e.essay(e.data["response_id"])

    if e.action is AuditAction.INSERT:
        text = f"{e.actor_name} requested a teacher review of {target}"
        if e.data.get("assigned_to") is not None:
            text += f" (assigned to {e.lookups.name(e.data['assigned_to'])})"
        return Event.REVIEW_REQUESTED, text, student_id

    if e.action is AuditAction.DELETE:
        return Event.REVIEW_DELETED, f"{e.actor_name} deleted the review request for {target}", student_id

    if status := e.status_change():
        if status[1] == "completed":
            return Event.REVIEW_COMPLETED, f"{e.actor_name} completed the review of {target}", student_id
        if status[1] == "cancelled":
            return Event.REVIEW_CANCELLED, f"{e.actor_name} cancelled the review request for {target}", student_id

    if assignee := e.status_change("assigned_to"):
        old_teacher, new_teacher = assignee
        if new_teacher is None:
            text = f"{e.actor_name} unassigned the review of {target} from {e.lookups.name(old_teacher)}"
        elif e.is_actor(new_teacher):
            text = f"{e.actor_name} took over the review of {target}"
            if old_teacher is not None:
                text += f" from {e.lookups.name(old_teacher)}"
        elif e.is_actor(old_teacher):
            text = f"{e.actor_name} passed the review of {target} to {e.lookups.name(new_teacher)}"
        elif old_teacher is None:
            text = f"{e.actor_name} assigned the review of {target} to {e.lookups.name(new_teacher)}"
        else:
            text = (f"{e.actor_name} reassigned the review of {target} "
                    f"from {e.lookups.name(old_teacher)} to {e.lookups.name(new_teacher)}")
        return Event.REVIEW_REASSIGNED, text, student_id

    return (Event.REVIEW_UPDATED,
            f"{e.actor_name} updated the review request for {target} ({e.fields_text()})", student_id)


# RESULTS

def _describe_result(e: _Entry) -> tuple[Event, str, int | None]:
    target, student_id = e.essay(e.data["response_id"])

    if e.action is AuditAction.INSERT:
        band = _band(e.data["overall_band"])
        if e.data["grader_type"] == "ai":
            return Event.RESULT_AI_GRADED, f"AI graded {target}: band {band}", student_id
        grader = e.actor_name if e.actor_id is not None else e.lookups.name(e.data.get("graded_by"))
        return Event.RESULT_TEACHER_GRADED, f"{grader} graded {target}: band {band}", student_id

    if e.action is AuditAction.DELETE:
        return Event.RESULT_DELETED, f"{e.actor_name} deleted a grade for {target}", student_id

    return Event.RESULT_UPDATED, f"{e.actor_name} updated a grade for {target} ({e.fields_text()})", student_id


def _band(value: Any) -> str:
    return f"{Decimal(str(value)):.1f}"


# EXTRA REVIEW PURCHASES

def _describe_extra_review(e: _Entry) -> tuple[Event, str, int]:
    student_id = e.data["user_id"]
    exam = e.exam(e.data["submission_id"], student_id)

    if e.action is AuditAction.INSERT:
        price = _format_plan_value("price", e.data["price"])
        return Event.EXTRA_REVIEW_PURCHASED, f"{e.actor_name} bought an extra teacher review for {exam} ({price})", student_id

    if e.action is AuditAction.DELETE:
        return Event.EXTRA_REVIEW_DELETED, f"{e.actor_name} deleted an extra review bought for {exam}", student_id

    return (Event.EXTRA_REVIEW_UPDATED,
            f"{e.actor_name} updated an extra review bought for {exam} ({e.fields_text()})", student_id)

DESCRIBERS = {
    AuditedTable.USERS: _describe_user,
    AuditedTable.SUBSCRIPTIONS: _describe_subscription,
    AuditedTable.SUBSCRIPTION_PLANS: _describe_plan,
    AuditedTable.TASKS: _describe_task,
    AuditedTable.SUBMISSIONS: _describe_submission,
    AuditedTable.REVIEW_REQUESTS: _describe_review_request,
    AuditedTable.RESULTS_OVERALL: _describe_result,
    AuditedTable.EXTRA_REVIEW_PURCHASES: _describe_extra_review,
}
