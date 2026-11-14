from datetime import datetime, timezone
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, Mock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session

import app.api.routes.admin_activity as routes
import app.main as main
import app.services.admin_activity as svc
from app.core.auth import get_current_user
from app.db.session import get_db
from app.schemas.admin_activity import ActivityEvent as Event, AuditedTable
from app.schemas.me import UserRoleEnum

NOW = datetime(2026, 11, 8, tzinfo=timezone.utc)
BASE = "/api/v1/admin/activity"

ADMIN = svc.ActivityUser(1, "Erika", "Admin", "erika@example.com")
SAM = svc.ActivityUser(42, "Sam", "Student", "sam@example.com")
TESS = svc.ActivityUser(7, "Tess", "Teacher", "tess@example.com")
TOM = svc.ActivityUser(8, "Tom", "Teacher", "tom@example.com")

LOOKUPS = svc.Lookups(
    users={u.user_id: u for u in (ADMIN, SAM, TESS, TOM)},
    plans={1: svc.PlanInfo("Free", "month"), 2: svc.PlanInfo("Standard", "month"), 3: svc.PlanInfo("Premium", "year")},
    essays={500: svc.EssayInfo(submission_id=123, student_id=42, task_number=1)},
    task_types={2: "Academic Task 2"},
    previous_plans={61: 2, 62: 2, 63: 3},  # renewal terms 61-63 follow a Standard, Standard and Premium term
)


def compiled(statement):
    return " ".join(str(statement.compile(
        dialect=postgresql.dialect(),
        compile_kwargs={"literal_binds": True},
    )).split())


def entry(table, action, old=None, new=None, by=None, record_id=1):
    return NS(id=900, logged_at=NOW, table_name=table, action=action, old_data=old, new_data=new,
              logged_by=by, record_id=record_id)


def update(table, before, after, by=None, record_id=1):
    return entry(table, "update", old=before, new={**before, **after}, by=by, record_id=record_id)


USER = {"first_name": "Sam", "last_name": "Student", "role_id": 1, "is_active": True, "timezone": "UTC",
        "updated_at": "2026-11-01", "updated_by": 1}
SUB = {"user_id": 42, "plan_id": 2, "status_id": 1, "start_date": "2026-01-06T15:45:00+00:00",
       "end_date": "2026-02-06T15:45:00+00:00", "cancelled_at": None, "scheduled_plan_id": None}
LEGACY_SUB = {"user_id": 42, "plan_id": 2, "status_id": 1, "started_at": "2026-01-06T15:45:00+00:00",
              "ended_at": "2026-02-06T15:45:00+00:00", "cancelled_at": None}
PLAN = {"name": "Premium", "billing_interval": "year", "price": 299.0, "reviews_per_month": 3, "is_active": True,
        "extra_review_price": None}
TASK = {"task_type_id": 2, "instruction": "Discuss.", "is_active": True, "prompt_embedding": None}
EXAM = {"user_id": 42, "status": "open", "submitted_at": None}
REQUEST = {"response_id": 500, "assigned_to": 7, "status": "pending", "closed_at": None, "result_id": None}
EXTRA = {"user_id": 42, "subscription_id": 100, "submission_id": 123, "price": 9.99}
RESULT = {"response_id": 500, "grader_type": "human", "graded_by": 7, "overall_band": 6.5, "revision": 2}


@pytest.mark.parametrize("row, event, message, subject", [
    # users
    (entry("users", "insert", new=USER, record_id=42), Event.USER_SIGNED_UP,
     "Sam Student signed up as a student", 42),
    (entry("users", "insert", new={**USER, "role_id": 3}, by=1, record_id=42), Event.USER_CREATED,
     "Erika Admin added Sam Student as an administrator", 42),
    (update("users", USER, {"is_active": False, "updated_at": "x"}, by=1, record_id=42), Event.USER_DEACTIVATED,
     "Erika Admin deactivated Sam Student's account", 42),
    (update("users", {**USER, "is_active": False}, {"is_active": True}, by=1, record_id=42), Event.USER_REACTIVATED,
     "Erika Admin reactivated Sam Student's account", 42),
    (update("users", USER, {"role_id": 2, "is_active": False}, by=1, record_id=42), Event.USER_DEACTIVATED,
     "Erika Admin deactivated Sam Student's account and changed their role from student to teacher", 42),
    (update("users", USER, {"timezone": "Australia/Adelaide"}, by=42, record_id=42), Event.USER_UPDATED,
     "Sam Student updated their details (timezone)", 42),
    (entry("users", "delete", old=USER, by=1, record_id=42), Event.USER_DELETED,
     "Erika Admin deleted Sam Student's account", 42),
    # subscriptions
    (entry("subscriptions", "insert", new={**SUB, "plan_id": 1}, by=42), Event.SUBSCRIPTION_STARTED,
     "Sam Student started on the Free plan", 42),
    (entry("subscriptions", "insert", new=SUB, by=42), Event.SUBSCRIPTION_STARTED,
     "Sam Student subscribed to Standard (monthly)", 42),
    (entry("subscriptions", "insert", new={**SUB, "plan_id": 3}, by=1), Event.SUBSCRIPTION_STARTED,
     "Erika Admin subscribed Sam Student to Premium (annual)", 42),
    (entry("subscriptions", "insert", new={**SUB, "plan_id": 1}, by=1), Event.SUBSCRIPTION_STARTED,
     "Erika Admin put Sam Student on the Free plan", 42),
    (entry("subscriptions", "insert", new=SUB, record_id=61), Event.SUBSCRIPTION_RENEWED,
     "Sam Student's Standard (monthly) subscription renewed", 42),
    (entry("subscriptions", "insert", new={**SUB, "plan_id": 1}, record_id=62), Event.SUBSCRIPTION_STARTED,
     "Sam Student moved to the Free plan", 42),
    (entry("subscriptions", "insert", new=SUB, record_id=63), Event.SUBSCRIPTION_STARTED,
     "Sam Student moved from Premium (annual) to Standard (monthly)", 42),
    # cancelling, scheduling and resuming wait for the end of the term
    (update("subscriptions", SUB, {"cancelled_at": "2026-01-20T00:00:00+00:00"}, by=42), Event.SUBSCRIPTION_CANCELLED,
     "Sam Student cancelled their Standard (monthly) subscription (ends 6 Feb 2026)", 42),
    (update("subscriptions", SUB, {"cancelled_at": "2026-01-20T00:00:00+00:00"}, by=1), Event.SUBSCRIPTION_CANCELLED,
     "Erika Admin cancelled Sam Student's Standard (monthly) subscription (ends 6 Feb 2026)", 42),
    (update("subscriptions", {**SUB, "cancelled_at": "x"}, {"cancelled_at": None, "scheduled_plan_id": 3}, by=42),
     Event.SUBSCRIPTION_CHANGE_SCHEDULED,
     "Sam Student scheduled their move from Standard (monthly) to Premium (annual) on 6 Feb 2026", 42),
    (update("subscriptions", {**SUB, "scheduled_plan_id": 3}, {"scheduled_plan_id": None}, by=42),
     Event.SUBSCRIPTION_RESUMED, "Sam Student resumed their Standard (monthly) subscription", 42),
    (update("subscriptions", {**SUB, "cancelled_at": "x"}, {"cancelled_at": None}, by=1),
     Event.SUBSCRIPTION_RESUMED, "Erika Admin resumed Sam Student's Standard (monthly) subscription", 42),
    # terms that end
    (update("subscriptions", SUB, {"status_id": 2, "cancelled_at": "x"}, by=42), Event.SUBSCRIPTION_ENDED,
     "Sam Student ended their Standard (monthly) subscription", 42),
    (update("subscriptions", {**SUB, "plan_id": 1}, {"status_id": 2}, by=42), Event.SUBSCRIPTION_ENDED,
     "Sam Student ended their Free plan", 42),
    (update("subscriptions", SUB, {"status_id": 2}, by=1), Event.SUBSCRIPTION_ENDED,
     "Erika Admin ended Sam Student's Standard (monthly) subscription", 42),
    (update("subscriptions", SUB, {"status_id": 3}), Event.SUBSCRIPTION_ENDED,
     "Sam Student's Standard (monthly) term ended", 42),
    (update("subscriptions", {**SUB, "cancelled_at": "x"}, {"status_id": 2}), Event.SUBSCRIPTION_ENDED,
     "Sam Student's Standard (monthly) term ended", 42),
    (update("subscriptions", SUB, {"plan_id": 3}, by=1), Event.SUBSCRIPTION_UPDATED,
     "Erika Admin moved Sam Student's subscription from Standard (monthly) to Premium (annual)", 42),
    (update("subscriptions", SUB, {"end_date": "2026-03-01T00:00:00+00:00"}, by=1), Event.SUBSCRIPTION_UPDATED,
     "Erika Admin updated Sam Student's Standard (monthly) subscription (end date)", 42),
    (entry("subscriptions", "insert", new={**SUB, "plan_id": 99}, by=42), Event.SUBSCRIPTION_STARTED,
     "Sam Student subscribed to plan #99", 42),
    # subscription_plans
    (entry("subscription_plans", "insert", new=PLAN, by=1), Event.PLAN_CREATED,
     "Erika Admin added the Premium (annual) plan at $299.00", None),
    (update("subscription_plans", PLAN, {"is_active": False}, by=1), Event.PLAN_DEACTIVATED,
     "Erika Admin deactivated the Premium (annual) plan", None),
    (update("subscription_plans", PLAN, {"price": 349.0, "reviews_per_month": None, "extra_review_price": 7.99}, by=1),
     Event.PLAN_UPDATED,
     "Erika Admin updated the Premium (annual) plan: price $299.00 → $349.00, reviews per month 3 → unlimited, "
     "extra review price none → $7.99", None),
    (update("subscription_plans", PLAN, {"name": "Pro"}, by=1), Event.PLAN_UPDATED,
     "Erika Admin updated the Premium (annual) plan: name Premium → Pro", None),
    # tasks
    (entry("tasks", "insert", new=TASK, by=1, record_id=31), Event.TASK_CREATED,
     "Erika Admin added Academic Task 2 prompt #31", None),
    (update("tasks", TASK, {"is_active": False, "updated_at": "x"}, by=1, record_id=31), Event.TASK_DEACTIVATED,
     "Erika Admin deactivated Academic Task 2 prompt #31", None),
    (update("tasks", TASK, {"instruction": "New.", "prompt_embedding": "[0.1]"}, record_id=31), Event.TASK_UPDATED,
     "System updated Academic Task 2 prompt #31 (instruction, search embedding)", None),
    # submissions
    (entry("submissions", "insert", new=EXAM, by=42, record_id=123), Event.EXAM_STARTED,
     "Sam Student started exam #123", 42),
    (update("submissions", EXAM, {"status": "submitted", "submitted_at": "x"}, by=42, record_id=123),
     Event.EXAM_SUBMITTED, "Sam Student submitted exam #123", 42),
    (update("submissions", EXAM, {"status": "submitted", "submitted_at": "x"}, record_id=123),
     Event.EXAM_AUTO_SUBMITTED, "Sam Student's exam #123 was submitted automatically when time ran out", 42),
    (update("submissions", EXAM, {"status": "abandoned"}, by=42, record_id=123), Event.EXAM_ABANDONED,
     "Sam Student abandoned exam #123", 42),
    (update("submissions", EXAM, {"started_at": "x"}, by=1, record_id=123), Event.EXAM_UPDATED,
     "Erika Admin updated Sam Student's exam #123 (started at)", 42),
    # review_requests
    (entry("review_requests", "insert", new=REQUEST, by=42), Event.REVIEW_REQUESTED,
     "Sam Student requested a teacher review of Task 1 of exam #123 (assigned to Tess Teacher)", 42),
    (update("review_requests", REQUEST, {"status": "cancelled", "closed_at": "x"}, by=42), Event.REVIEW_CANCELLED,
     "Sam Student cancelled the review request for Task 1 of exam #123", 42),
    (update("review_requests", REQUEST, {"status": "completed", "assigned_to": 8, "result_id": 9}, by=8),
     Event.REVIEW_COMPLETED, "Tom Teacher completed the review of Task 1 of Sam Student's exam #123", 42),
    (update("review_requests", REQUEST, {"assigned_to": 8}, by=1), Event.REVIEW_REASSIGNED,
     "Erika Admin reassigned the review of Task 1 of Sam Student's exam #123 from Tess Teacher to Tom Teacher", 42),
    (update("review_requests", REQUEST, {"assigned_to": 8}, by=7), Event.REVIEW_REASSIGNED,
     "Tess Teacher passed the review of Task 1 of Sam Student's exam #123 to Tom Teacher", 42),
    (update("review_requests", REQUEST, {"assigned_to": 8}, by=8), Event.REVIEW_REASSIGNED,
     "Tom Teacher took over the review of Task 1 of Sam Student's exam #123 from Tess Teacher", 42),
    (entry("review_requests", "insert", new={**REQUEST, "response_id": 777}, by=42), Event.REVIEW_REQUESTED,
     "Sam Student requested a teacher review of essay #777 (assigned to Tess Teacher)", None),
    # results_overall
    (entry("results_overall", "insert", new={**RESULT, "grader_type": "ai", "graded_by": None, "overall_band": 6.0}),
     Event.RESULT_AI_GRADED, "AI graded Task 1 of Sam Student's exam #123: band 6.0", 42),
    (entry("results_overall", "insert", new=RESULT, by=7), Event.RESULT_TEACHER_GRADED,
     "Tess Teacher graded Task 1 of Sam Student's exam #123: band 6.5", 42),
    (update("results_overall", RESULT, {"feedback_summary": "x"}, by=1), Event.RESULT_UPDATED,
     "Erika Admin updated a grade for Task 1 of Sam Student's exam #123 (feedback summary)", 42),
    # extra_review_purchases
    (entry("extra_review_purchases", "insert", new=EXTRA, by=42), Event.EXTRA_REVIEW_PURCHASED,
     "Sam Student bought an extra teacher review for exam #123 ($9.99)", 42),
    (update("extra_review_purchases", EXTRA, {"price": 0.0}, by=1), Event.EXTRA_REVIEW_UPDATED,
     "Erika Admin updated an extra review bought for Sam Student's exam #123 (price)", 42),
    (entry("extra_review_purchases", "delete", old=EXTRA, by=1), Event.EXTRA_REVIEW_DELETED,
     "Erika Admin deleted an extra review bought for Sam Student's exam #123", 42),
])
def test_describe_entry(row, event, message, subject):
    item = svc.describe_entry(row, LOOKUPS)

    assert item.event == event
    assert item.message == message
    assert (item.subject.user_id if item.subject else None) == subject


def test_describe_entry_fills_in_actor_and_row_details():
    item = svc.describe_entry(update("users", USER, {"timezone": "x", "updated_at": "y"}, by=1, record_id=42), LOOKUPS)

    assert item.actor == ADMIN
    assert (item.id, item.logged_at, item.table, item.action, item.record_id) == (900, NOW, "users", "update", 42)
    assert item.changed_fields == ["timezone"]  # updated_at is bookkeeping


def test_system_change_has_no_actor_but_sign_up_shows_new_user():
    renewal = svc.describe_entry(entry("subscriptions", "insert", new=SUB), LOOKUPS)
    sign_up = svc.describe_entry(entry("users", "insert", new=USER, record_id=42), LOOKUPS)

    assert renewal.actor is None
    assert sign_up.actor == SAM
    assert renewal.changed_fields == sign_up.changed_fields == []


def test_legacy_subscription_payload_uses_current_field_names():
    item = svc.describe_entry(
        update(
            "subscriptions",
            LEGACY_SUB,
            {"cancelled_at": "2026-01-20T00:00:00+00:00"},
            by=42,
        ),
        LOOKUPS,
    )

    assert item.event == Event.SUBSCRIPTION_CANCELLED
    assert item.message == (
        "Sam Student cancelled their Standard (monthly) subscription "
        "(ends 6 Feb 2026)"
    )
    assert item.changed_fields == ["cancelled_at"]


def test_unknown_user_is_named_by_id():
    item = svc.describe_entry(entry("submissions", "insert", new={**EXAM, "user_id": 5}, by=5, record_id=1), LOOKUPS)

    assert item.message == "user #5 started exam #1"
    assert item.actor is None and item.subject is None


# QUERY

@pytest.fixture
def db():
    db = MagicMock(spec=Session)
    db.scalars.return_value.all.return_value = []
    return db


def test_list_activity_default_query_hides_system_changes_except_sign_ups(db):
    assert svc.list_activity(db) == []

    sql = compiled(db.scalars.call_args.args[0])
    assert "ORDER BY audit_log.logged_at DESC, audit_log.id DESC" in sql
    assert "LIMIT 50 OFFSET 0" in sql
    assert ("audit_log.logged_by IS NOT NULL OR audit_log.table_name = 'users' AND audit_log.action = 'insert'") in sql
    db.execute.assert_not_called()  # nothing to look up


def test_list_activity_filters(db):
    svc.list_activity(db, limit=10, offset=20, table=AuditedTable.SUBSCRIPTIONS, actor_id=7,
                      since=NOW, until=NOW, include_system=True)

    sql = compiled(db.scalars.call_args.args[0])
    assert "audit_log.table_name = 'subscriptions'" in sql
    assert "audit_log.logged_by = 7" in sql
    assert "audit_log.logged_at >= '2026-11-08 00:00:00+00:00'" in sql
    assert "audit_log.logged_at < '2026-11-08 00:00:00+00:00'" in sql
    assert "IS NOT NULL" not in sql
    assert "LIMIT 10 OFFSET 20" in sql


def test_load_lookups_batches_names_plans_essays_and_task_types(db):
    renewal_start = "2026-02-06T15:45:00+00:00"
    rows = [
        entry("subscriptions", "update", old={**SUB, "plan_id": 1}, new={**SUB, "scheduled_plan_id": 4}, by=1),
        entry("subscriptions", "insert", new={**LEGACY_SUB, "started_at": renewal_start}, record_id=61),  # legacy renewal
        entry("review_requests", "update", old=REQUEST, new={**REQUEST, "assigned_to": 8}, by=8),
        entry("tasks", "insert", new=TASK, by=1),
    ]
    db.execute.return_value.all.side_effect = [
        [(500, 123, 42, 1)],                                     # essays
        [(42, datetime.fromisoformat(renewal_start), 3)],        # the term each renewal follows
        [(1, "Erika", "Admin", "e@x"), (42, "Sam", "Student", "s@x"), (7, "Tess", "T", "t@x"), (8, "Tom", "T", "o@x")],
        [(1, "Free", "month"), (2, "Standard", "month"), (3, "Premium", "month"), (4, "Standard", "year")],
        [(2, "Academic Task 2")],                                # task types
    ]

    lookups = svc._load_lookups(db, rows)

    assert lookups.essays == {500: svc.EssayInfo(123, 42, 1)}
    assert lookups.previous_plans == {61: 3}
    assert set(lookups.users) == {1, 42, 7, 8}
    assert lookups.plans[1] == svc.PlanInfo("Free", "month")
    assert lookups.task_types == {2: "Academic Task 2"}

    previous_sql = compiled(db.execute.call_args_list[1].args[0])
    assert "(subscriptions.user_id, subscriptions.end_date) IN" in previous_sql
    plans_sql = compiled(db.execute.call_args_list[3].args[0])
    for plan_id in (1, 2, 3, 4):  # plan, scheduled plan and the renewal's previous plan
        assert str(plan_id) in plans_sql

    users_sql = compiled(db.execute.call_args_list[2].args[0])
    assert "users.id IN (" in users_sql
    for user_id in (1, 42, 7, 8):
        assert str(user_id) in users_sql


# ROUTE

@pytest.fixture
def api(monkeypatch):
    db = MagicMock(spec=Session)

    current = Mock()
    current.user = NS(
        id=1,
        role_id=UserRoleEnum.ADMIN.database_id,
        first_name="Erika",
        last_name="Admin",
        timezone="Australia/Brisbane",
    )

    overrides = main.app.dependency_overrides.copy()
    main.app.dependency_overrides.clear()
    main.app.dependency_overrides[get_db] = lambda: db
    main.app.dependency_overrides[get_current_user] = lambda: current
    monkeypatch.setattr(main.settings, "environment", "test")

    try:
        with TestClient(main.app) as client:
            yield NS(
                client=client,
                db=db,
                current=current,
            )
    finally:
        main.app.dependency_overrides.clear()
        main.app.dependency_overrides.update(overrides)


def test_route_returns_activity_and_passes_filters(api, monkeypatch):
    item = svc.describe_entry(entry("subscriptions", "insert", new=SUB, by=1), LOOKUPS)
    service = Mock(return_value=[item])
    monkeypatch.setattr(routes, "list_activity", service)

    response = api.client.get(BASE, params={"limit": 5, "offset": 10, "table": "subscriptions", "actor_id": 1,
                                            "since": "2026-11-01T00:00:00Z", "include_system": "true"})

    assert response.status_code == 200
    assert response.json() == [{
        "id": 900, "logged_at": "2026-11-08T00:00:00Z", "event": "subscription.started",
        "message": "Erika Admin subscribed Sam Student to Standard (monthly)",
        "actor": {"user_id": 1, "first_name": "Erika", "last_name": "Admin", "email": "erika@example.com"},
        "subject": {"user_id": 42, "first_name": "Sam", "last_name": "Student", "email": "sam@example.com"},
        "table": "subscriptions", "action": "insert", "record_id": 1, "changed_fields": [],
    }]
    kwargs = service.call_args.kwargs
    assert (kwargs["limit"], kwargs["offset"], kwargs["table"], kwargs["actor_id"]) == (5, 10, AuditedTable.SUBSCRIPTIONS, 1)
    assert kwargs["since"] == datetime(2026, 11, 1, tzinfo=timezone.utc)
    assert kwargs["until"] is None and kwargs["include_system"] is True


def test_route_defaults(api, monkeypatch):
    service = Mock(return_value=[])
    monkeypatch.setattr(routes, "list_activity", service)

    assert api.client.get(BASE).json() == []
    kwargs = service.call_args.kwargs
    assert (kwargs["limit"], kwargs["offset"], kwargs["table"], kwargs["include_system"]) == (50, 0, None, False)


@pytest.mark.parametrize("params", [{"table": "sessions"}, {"limit": 0}, {"limit": 201}, {"offset": -1}])
def test_route_rejects_bad_params(api, monkeypatch, params):
    monkeypatch.setattr(routes, "list_activity", Mock())

    assert api.client.get(BASE, params=params).status_code == 422


@pytest.mark.parametrize("role", [UserRoleEnum.STUDENT, UserRoleEnum.TEACHER])
def test_route_is_admin_only(api, monkeypatch, role):
    service = Mock()
    monkeypatch.setattr(routes, "list_activity", service)
    api.current.user.role_id = role.database_id

    assert api.client.get(BASE).status_code == 403
    service.assert_not_called()

def test_report_route_returns_pdf_and_passes_filters(
    api,
    monkeypatch,
):
    report = NS(total_events=12)
    build = Mock(return_value=report)
    render = Mock(return_value=b"%PDF-1.7 test")

    monkeypatch.setattr(routes, "build_activity_report", build)
    monkeypatch.setattr(routes, "render_activity_report", render)

    response = api.client.get(
        f"{BASE}/report.pdf",
        params={
            "table": "submissions",
            "actor_id": 42,
            "since": "2026-11-01T00:00:00Z",
            "until": "2026-11-08T00:00:00Z",
            "include_system": "true",
        },
    )

    assert response.status_code == 200
    assert response.content == b"%PDF-1.7 test"
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["pragma"] == "no-cache"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["content-disposition"].startswith(
        'attachment; filename="admin-activity-'
    )

    build.assert_called_once()
    assert build.call_args.args == (api.db,)

    build_kwargs = build.call_args.kwargs

    assert build_kwargs["generated_by"] == "Erika Admin"
    assert build_kwargs["timezone_name"] == "Australia/Brisbane"
    assert build_kwargs["generated_at"].tzinfo is timezone.utc

    filters = build_kwargs["filters"]

    assert filters.table == AuditedTable.SUBMISSIONS
    assert filters.actor_id == 42
    assert filters.include_system is True
    assert filters.since == datetime(
        2026,
        11,
        1,
        tzinfo=timezone.utc,
    )
    assert filters.until == datetime(
        2026,
        11,
        8,
        tzinfo=timezone.utc,
    )

    render.assert_called_once_with(report)


@pytest.mark.parametrize(
    "params",
    [
        {"since": "2026-11-08T00:00:00Z",
         "until": "2026-11-01T00:00:00Z"},
        {"since": "2026-11-01T00:00:00"},
        {"limit": 10},
        {"offset": 10},
    ],
)
def test_report_route_rejects_invalid_or_pagination_params(
    api,
    monkeypatch,
    params,
):
    service = Mock()
    monkeypatch.setattr(routes, "build_activity_report", service)

    response = api.client.get(
        f"{BASE}/report.pdf",
        params=params,
    )

    assert response.status_code == 422
    service.assert_not_called()


@pytest.mark.parametrize(
    "role",
    [UserRoleEnum.STUDENT, UserRoleEnum.TEACHER],
)
def test_report_route_is_admin_only(api, monkeypatch, role):
    service = Mock()
    monkeypatch.setattr(routes, "build_activity_report", service)
    api.current.user.role_id = role.database_id

    response = api.client.get(f"{BASE}/report.pdf")

    assert response.status_code == 403
    service.assert_not_called()
