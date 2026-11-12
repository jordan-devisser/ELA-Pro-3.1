from datetime import datetime, timedelta, timezone
from itertools import count
from types import SimpleNamespace as NS
from unittest.mock import MagicMock

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session

import app.services.submissions as svc
from app.models.tables import (
    GradingJobs,
    SubmissionDrafts,
    SubmissionResponses,
    Submissions,
)
from app.schemas.submission import (
    ExamType,
    SubmissionFinalizationReason as Reason,
)

START = datetime(2026, 10, 15, tzinfo=timezone.utc)
END = START + timedelta(hours=1)


def assert_sql(statement, *fragments):
    sql = " ".join(str(statement.compile(
        dialect=postgresql.dialect(),
        compile_kwargs={"literal_binds": True},
    )).split())

    for fragment in fragments:
        assert fragment in sql


@pytest.fixture
def state(monkeypatch):
    tasks = [
        NS(
            id=11,
            task_type_id=1,
            instruction="Describe the chart",
            image_url="https://example.com/chart.png",
            task_type=NS(
                name="Academic Task 1",
                task_number=1,
                min_words=150,
                time_limit_mins=20,
            ),
        ),
        NS(
            id=22,
            task_type_id=2,
            instruction="Discuss the topic",
            image_url=None,
            task_type=NS(
                name="Academic Task 2",
                task_number=2,
                min_words=250,
                time_limit_mins=40,
            ),
        ),
    ]
    drafts = [
        SubmissionDrafts(
            submission_id=100,
            task_id=task.id,
            draft_text="Saved answer",
            word_count=2,
            server_saved_at=START,
        )
        for task in tasks
    ]

    db = MagicMock(spec=Session)
    added = []
    db.add.side_effect = added.append
    db.add_all.side_effect = added.extend
    ids = count(100)

    def flush():
        for obj in added:
            if isinstance(obj, (
                Submissions, SubmissionResponses, GradingJobs,
            )):
                if obj.id is None:
                    obj.id = next(ids)

    db.flush.side_effect = flush

    result = NS(
        db=db,
        added=added,
        tasks=tasks,
        drafts=drafts,
        rows=list(zip(drafts, tasks)),
        now=START + timedelta(seconds=30),
        submission=NS(
            id=100,
            user_id=42,
            started_at=START,
            submitted_at=None,
            status="open",
        ),
    )

    db.scalar.return_value = result.submission
    db.execute.return_value.all.return_value = result.rows
    db.execute.return_value.one_or_none.return_value = result.rows[0]

    class Clock:
        @classmethod
        def now(cls, tz):
            assert tz == timezone.utc
            return result.now

    monkeypatch.setattr(svc, "datetime", Clock)
    return result


def save(st, **overrides):
    kwargs = dict(
        student_id=42,
        submission_id=100,
        task_id=11,
        draft_text="A newer answer",
        base_server_saved_at=START,
    )
    kwargs.update(overrides)
    return svc.autosave_submission_draft_for_student(st.db, **kwargs)


def submit(st, **overrides):
    kwargs = dict(
        student_id=42,
        submission_id=100,
        final_drafts_by_task_id={
            11: "Final first answer",
            22: "",
        },
        now=st.now,
    )
    kwargs.update(overrides)
    return svc.submit_submission_for_student(st.db, **kwargs)


@pytest.mark.parametrize("text, expected", [
    ("", 0),
    (" \n\t ", 0),
    ("one two\nthree", 3),
    ("don't re-enter", 2),
    ("Hello, world!", 2),
    ("...", 0),
])
def test_word_count(text, expected):
    assert svc._count_words(text) == expected


@pytest.mark.parametrize("ids, expected", [
    ((1, 2), ExamType.academic),
    ((2, 1), ExamType.academic),
    ((3, 4), ExamType.general),
    ((4, 3), ExamType.general),
    ((1, 4), None),
])
def test_infer_exam_type(ids, expected):
    assert svc._infer_exam_type(
        NS(task_type_id=ids[0]),
        NS(task_type_id=ids[1]),
    ) == expected


@pytest.mark.parametrize("exam_type, type_ids", [
    (ExamType.academic, (1, 2)),
    (ExamType.general, (3, 4)),
])
def test_begin_creates_submission_and_two_empty_drafts(
    state, exam_type, type_ids,
):
    st = state
    for task, type_id in zip(st.tasks, type_ids):
        task.task_type_id = type_id
    st.db.scalar.side_effect = [None, *st.tasks]

    result = svc.begin_submission_for_student(
        st.db,
        student_id=42,
        exam_type=exam_type,
    )

    assert result.exam_type == exam_type
    assert result.started_at == st.now
    assert result.duration_seconds == 3600
    assert result.ends_at == st.now + timedelta(hours=1)
    assert (result.task_1.task_id, result.task_2.task_id) == (11, 22)
    assert result.task_1.instruction == st.tasks[0].instruction
    assert result.task_1.image_url == st.tasks[0].image_url
    assert result.task_2.min_words == 250

    submission, *drafts = st.added
    assert isinstance(submission, Submissions)
    assert submission.user_id == 42
    assert submission.submitted_at is None
    assert submission.status == "open"
    assert result.submission_id == submission.id
    assert len(drafts) == 2

    for draft in drafts:
        assert isinstance(draft, SubmissionDrafts)
        assert draft.submission_id == submission.id
        assert draft.draft_text == ""
        assert draft.word_count == 0
        assert draft.server_saved_at == st.now

    lock = st.db.execute.call_args
    assert "pg_advisory_xact_lock" in str(lock.args[0])
    assert lock.args[1] == {"lock_key": 42}
    assert st.db.method_calls[0][0] == "execute"

    assert_sql(
        st.db.scalar.call_args_list[0].args[0],
        "submissions.user_id = 42",
        "submissions.status = 'open'",
    )
    for call, type_id in zip(
        st.db.scalar.call_args_list[1:], type_ids,
    ):
        assert_sql(
            call.args[0],
            f"tasks.task_type_id = {type_id}",
            "tasks.is_active IS true",
            "ORDER BY random()",
            "LIMIT 1",
        )

    # The route owns the transaction.
    st.db.commit.assert_not_called()


def test_begin_rejects_existing_open_submission(state):
    state.db.scalar.return_value = 99

    with pytest.raises(svc.SubmissionAlreadyInProgressError):
        svc.begin_submission_for_student(
            state.db,
            student_id=42,
            exam_type=ExamType.academic,
        )

    assert state.added == []


@pytest.mark.parametrize("missing_index", [0, 1])
def test_begin_rejects_missing_active_task(state, missing_index):
    selected = list(state.tasks)
    selected[missing_index] = None
    state.db.scalar.side_effect = [None, *selected]

    with pytest.raises(svc.SubmissionPreparationUnavailableError):
        svc.begin_submission_for_student(
            state.db,
            student_id=42,
            exam_type=ExamType.academic,
        )

    assert state.added == []


def test_current_exam_restores_drafts_and_original_deadline(state):
    result = svc.get_current_submission_for_student(
        state.db, student_id=42,
    )

    assert result.submission_id == 100
    assert result.exam_type == ExamType.academic
    assert result.started_at == START
    assert result.duration_seconds == 3600
    assert result.ends_at == END
    assert result.task_1.draft_text == "Saved answer"
    assert result.task_2.word_count == 2

    assert_sql(
        state.db.scalar.call_args.args[0],
        "submissions.user_id = 42",
        "submissions.status = 'open'",
        "ORDER BY submissions.started_at DESC",
        "LIMIT 1",
    )
    assert state.added == []


def test_current_exam_missing(state):
    state.db.scalar.return_value = None

    with pytest.raises(svc.OpenSubmissionNotFoundError):
        svc.get_current_submission_for_student(
            state.db, student_id=42,
        )


@pytest.mark.parametrize("operation, error", [
    ("current", svc.SubmissionPreparationUnavailableError),
    ("autosave", svc.SubmissionPreparationUnavailableError),
    ("submit", svc.SubmissionFinalizationUnavailableError),
    ("timeout", svc.SubmissionFinalizationUnavailableError),
])
@pytest.mark.parametrize("row_count", [0, 1, 3])
def test_operations_reject_incomplete_or_extra_drafts(
    state, operation, error, row_count,
):
    state.db.execute.return_value.all.return_value = (
        state.rows * 2
    )[:row_count]

    with pytest.raises(error):
        if operation == "current":
            svc.get_current_submission_for_student(
                state.db, student_id=42,
            )
        elif operation == "autosave":
            save(state)
        elif operation == "submit":
            submit(state)
        else:
            svc.finalize_timed_out_submission(
                state.db, submission_id=100, now=END,
            )

    assert state.added == []
    state.db.flush.assert_not_called()


def test_get_draft_returns_task_metadata_and_scopes_to_owner(state):
    result = svc.get_submission_task_draft_for_student(
        state.db,
        student_id=42,
        submission_id=100,
        task_id=11,
    )

    assert result.task_id == 11
    assert result.task_type_id == 1
    assert result.task_type_name == "Academic Task 1"
    assert result.task_number == 1
    assert result.min_words == 150
    assert result.instruction == state.tasks[0].instruction
    assert result.image_url == state.tasks[0].image_url
    assert result.draft_text == "Saved answer"
    assert result.word_count == 2
    assert result.server_saved_at == START

    assert_sql(
        state.db.execute.call_args.args[0],
        "submission_drafts.submission_id = 100",
        "submission_drafts.task_id = 11",
        "submissions.user_id = 42",
        "submissions.status = 'open'",
    )


def test_get_draft_missing(state):
    state.db.execute.return_value.one_or_none.return_value = None

    with pytest.raises(svc.SubmissionDraftNotFoundError):
        svc.get_submission_task_draft_for_student(
            state.db,
            student_id=42,
            submission_id=100,
            task_id=11,
        )


def test_autosave_updates_only_requested_draft_before_deadline(state):
    state.now = END - timedelta(microseconds=1)

    result = save(state)

    assert (
        result.submission_id, result.task_id, result.word_count,
    ) == (100, 11, 3)
    assert result.server_saved_at == state.now
    assert state.drafts[0].draft_text == "A newer answer"
    assert state.drafts[1].draft_text == "Saved answer"
    assert state.drafts[1].server_saved_at == START

    state.db.flush.assert_called_once()
    state.db.commit.assert_not_called()

    assert_sql(
        state.db.scalar.call_args.args[0],
        "submissions.id = 100",
        "submissions.user_id = 42",
        "FOR UPDATE",
    )
    assert_sql(
        state.db.execute.call_args.args[0],
        "submission_drafts.submission_id = 100",
        "FOR UPDATE OF submission_drafts",
    )


@pytest.mark.parametrize("delta", [-1, 1])
def test_autosave_rejects_mismatched_timestamp_without_overwrite(
    state, delta,
):
    with pytest.raises(svc.SubmissionDraftConflictError) as exc:
        save(
            state,
            base_server_saved_at=START + timedelta(seconds=delta),
        )

    assert exc.value.current_server_saved_at == START
    assert exc.value.current_word_count == 2
    assert state.drafts[0].draft_text == "Saved answer"
    state.db.flush.assert_not_called()


@pytest.mark.parametrize("delta", [0, 1])
def test_autosave_rejects_at_or_after_deadline(state, delta):
    state.now = END + timedelta(seconds=delta)

    with pytest.raises(svc.SubmissionExpiredError) as exc:
        save(state)

    assert exc.value.ends_at == END
    assert state.drafts[0].draft_text == "Saved answer"
    state.db.flush.assert_not_called()


@pytest.mark.parametrize("closed", [False, True])
@pytest.mark.parametrize("operation, error", [
    ("autosave", svc.SubmissionDraftNotFoundError),
    ("submit", None),
    ("timeout", None),
])
def test_missing_or_closed_submission(state, closed, operation, error):
    if closed:
        state.submission.submitted_at = START
        state.submission.status = "submitted"
    else:
        state.db.scalar.return_value = None

    if error is None:
        error = (
            svc.SubmissionAlreadyFinalizedError
            if closed
            else svc.SubmissionFinalizationNotFoundError
        )

    with pytest.raises(error) as exc:
        if operation == "autosave":
            save(state)
        elif operation == "submit":
            submit(state)
        else:
            svc.finalize_timed_out_submission(
                state.db, submission_id=100, now=END,
            )

    if closed and operation != "autosave":
        assert exc.value.submitted_at == START

    assert state.added == []
    state.db.execute.assert_not_called()


def test_autosave_rejects_task_outside_exam(state):
    with pytest.raises(svc.SubmissionDraftNotFoundError):
        save(state, task_id=999)

    state.db.flush.assert_not_called()


def assert_finalized(st, result, texts, when, reason):
    responses = [
        obj for obj in st.added
        if isinstance(obj, SubmissionResponses)
    ]
    jobs = [
        obj for obj in st.added
        if isinstance(obj, GradingJobs)
    ]

    assert len(responses) == len(jobs) == len(result.responses) == 2
    assert [response.response_text for response in responses] == texts
    assert result.submission_id == 100
    assert result.submitted_at == st.submission.submitted_at == when
    assert st.submission.status == "submitted"
    assert result.finalization_reason == reason

    for response, job, returned in zip(
        responses, jobs, result.responses,
    ):
        assert response.submission_id == 100
        assert response.word_count == svc._count_words(
            response.response_text,
        )
        assert job.response_id == response.id
        assert job.status == "pending"
        assert job.next_attempt_at == when
        assert returned.task_id == response.task_id
        assert returned.response_id == response.id
        assert returned.grading_job_id == job.id
        assert returned.word_count == response.word_count

    st.db.commit.assert_not_called()


def test_submit_saves_final_text_and_creates_responses_and_jobs(state):
    result = submit(state)

    assert_finalized(
        state,
        result,
        ["Final first answer", ""],
        state.now,
        Reason.student_submitted,
    )
    assert state.drafts[0].draft_text == "Final first answer"
    assert state.drafts[1].word_count == 0
    assert all(
        draft.server_saved_at == state.now
        for draft in state.drafts
    )

    assert_sql(
        state.db.scalar.call_args.args[0],
        "submissions.id = 100",
        "submissions.user_id = 42",
        "FOR UPDATE",
    )
    assert_sql(
        state.db.execute.call_args.args[0],
        "FOR UPDATE OF submission_drafts",
    )


@pytest.mark.parametrize("delta", [0, 1])
@pytest.mark.parametrize("caller", ["student", "worker"])
def test_expired_finalization_uses_saved_text_and_exact_deadline(
    state, caller, delta,
):
    state.now = END + timedelta(seconds=delta)

    if caller == "student":
        result = submit(state)
    else:
        # Omitting now exercises the service's UTC clock default.
        result = svc.finalize_timed_out_submission(
            state.db, submission_id=100,
        )

    assert_finalized(
        state,
        result,
        ["Saved answer", "Saved answer"],
        END,
        Reason.timed_out,
    )
    assert all(
        draft.server_saved_at == START
        for draft in state.drafts
    )


def test_timeout_worker_cannot_finalize_early(state):
    with pytest.raises(svc.SubmissionNotExpiredError) as exc:
        svc.finalize_timed_out_submission(
            state.db,
            submission_id=100,
            now=END - timedelta(microseconds=1),
        )

    assert exc.value.ends_at == END
    assert state.submission.submitted_at is None
    assert state.added == []


@pytest.mark.parametrize("drafts", [
    {11: "Only one"},
    {11: "A", 999: "B"},
])
def test_submit_rejects_task_set_mismatch_before_modifying_drafts(
    state, drafts,
):
    with pytest.raises(svc.SubmissionFinalizationUnavailableError):
        submit(state, final_drafts_by_task_id=drafts)

    assert all(
        draft.draft_text == "Saved answer"
        for draft in state.drafts
    )
    assert state.submission.submitted_at is None
    assert state.added == []

@pytest.mark.parametrize("operation, error", [
    ("autosave", svc.SubmissionDraftNotFoundError),
    ("submit", svc.SubmissionFinalizationNotFoundError),
    ("timeout", svc.SubmissionFinalizationNotFoundError),
])
def test_abandoned_submission_cannot_be_saved_or_finalized(state, operation, error):
    state.submission.status = "abandoned"

    with pytest.raises(error):
        if operation == "autosave":
            save(state)
        elif operation == "submit":
            submit(state)
        else:
            svc.finalize_timed_out_submission(
                state.db, submission_id=100, now=END,
            )

    assert state.submission.status == "abandoned"
    assert state.added == []
    state.db.execute.assert_not_called()

# ABANDON SUBMISSION


def test_abandon_open_submission_marks_it_abandoned(state):
    result = svc.abandon_submission_for_student(
        state.db,
        student_id=42,
        submission_id=100,
    )

    assert result is None
    assert state.submission.status == "abandoned"
    assert state.submission.submitted_at is None

    state.db.flush.assert_called_once()
    state.db.commit.assert_not_called()

    assert_sql(
        state.db.scalar.call_args.args[0],
        "submissions.id = 100",
        "submissions.user_id = 42",
        "FOR UPDATE",
    )


@pytest.mark.parametrize(
    "existing_status",
    ["submitted", "abandoned"],
)
def test_abandon_rejects_non_open_submission(
    state,
    existing_status,
):
    state.submission.status = existing_status

    with pytest.raises(
        svc.SubmissionAbandonmentNotFoundError
    ):
        svc.abandon_submission_for_student(
            state.db,
            student_id=42,
            submission_id=100,
        )

    assert state.submission.status == existing_status
    state.db.flush.assert_not_called()


def test_abandon_rejects_missing_or_non_owned_submission(state):
    # A non-owned submission is also absent from the owner-scoped query.
    state.db.scalar.return_value = None

    with pytest.raises(
        svc.SubmissionAbandonmentNotFoundError
    ):
        svc.abandon_submission_for_student(
            state.db,
            student_id=42,
            submission_id=100,
        )

    state.db.flush.assert_not_called()

    assert_sql(
        state.db.scalar.call_args.args[0],
        "submissions.id = 100",
        "submissions.user_id = 42",
        "FOR UPDATE",
    )



# TERMS THAT HAVE ENDED BUT THE RENEWAL WORKER HASN'T CAUGHT UP WITH YET
# The worker runs every 30 seconds at best. Until it does, the ended term is still Active, so every change works out the
# current term first (find_current_term).

ENDED = datetime(2026, 4, 20, 9, 0, tzinfo=timezone.utc)   # three and a half hours before NOW


def ended_term(**overrides):
    return make_subscription(start_date=datetime(2026, 3, 20, 9, 0, tzinfo=timezone.utc), end_date=ENDED, **overrides)


def patch_rollover(monkeypatch, user, subscription, plan, *, plans=()):
    # What the database would do: find the active row, and start each new term as a new row
    patch_current(monkeypatch, user, subscription, plan)
    created = []

    def create_row(db, *, user_id, plan, start_date):
        row = make_subscription(subscription_id=200 + len(created), user_id=user_id, plan_id=plan.id,
                                start_date=start_date, end_date=svc.calculate_term_end(start_date, plan))
        created.append(row)
        return row

    monkeypatch.setattr(svc, "start_subscription_term", create_row)
    monkeypatch.setattr(svc, "_configured_free_plan", lambda db: make_plan(**FREE))
    by_id = {p.id: p for p in plans}
    monkeypatch.setattr(svc, "_configured_plan", lambda db, plan_id: by_id[plan_id])
    return created


def audit_settings(db):
    return [call.args[0].text for call in db.connection.return_value.execute.call_args_list]


def test_find_current_term_rolls_over_an_ended_term_as_the_system(monkeypatch):
    db = MagicMock(spec=Session)
    db.info = {"audit_user_id": 42}
    old = ended_term()
    created = patch_rollover(monkeypatch, make_user(), old, make_plan())

    current, plan = svc.find_current_term(db, user_id=42, now=NOW)

    assert old.status_id == SubscriptionStatusEnum.EXPIRED.database_id
    assert old.end_date == ENDED
    assert current is created[0]
    assert (current.start_date, current.end_date, current.plan_id) == (ENDED, svc.add_months(ENDED, 1), 2)
    # Logged as the renewal, not as whatever the student was doing: app.user_id cleared, then put back
    assert audit_settings(db) == [
        "SELECT set_config('app.user_id', '', true)",
        "SELECT set_config('app.user_id', :user_id, true)",
    ]


def test_find_current_term_leaves_a_current_term_alone(monkeypatch):
    db = MagicMock(spec=Session)
    current = make_subscription()
    created = patch_rollover(monkeypatch, make_user(), current, make_plan())

    assert svc.find_current_term(db, user_id=42, now=NOW) == (current, make_plan())
    assert created == []
    db.connection.assert_not_called()


def test_cancel_after_the_term_ended_cancels_the_renewed_term(monkeypatch):
    db = MagicMock(spec=Session)
    old = ended_term()
    created = patch_rollover(monkeypatch, make_user(), old, make_plan())
    db.scalar.return_value = ENDED   # the page still had the old term's id

    with pytest.raises(HTTPException) as exc_info:
        svc.cancel_paid_subscription(db, user_id=42, subscription_id=100, now=NOW)

    # The old term renewed rather than being cancelled, and the student is told to refresh
    assert exc_info.value.status_code == status.HTTP_409_CONFLICT
    assert "moved to a new term since this page was loaded" in exc_info.value.detail
    assert (old.status_id, old.cancelled_at) == (SubscriptionStatusEnum.EXPIRED.database_id, None)
    db.commit.assert_not_called()

    # With the renewed term's id, the cancellation lands on it and it runs to its own end
    [renewed] = created
    monkeypatch.setattr(svc, "find_active_subscription_with_plan", lambda db, user_id, for_update: (renewed, make_plan()))
    response = svc.cancel_paid_subscription(db, user_id=42, subscription_id=renewed.id, now=NOW)

    assert (renewed.cancelled_at, renewed.end_date) == (NOW, svc.add_months(ENDED, 1))
    assert (response.id, response.cancels_at_period_end) == (renewed.id, True)


def test_downgrade_after_the_term_ended_waits_for_the_renewed_term(monkeypatch):
    db = MagicMock(spec=Session)
    premium, standard = make_plan(**PREMIUM_MONTHLY), make_plan()
    old = ended_term(plan_id=3)
    created = patch_rollover(monkeypatch, make_user(), old, premium, plans=[standard])

    response = svc.change_subscription_plan(db, user_id=42, new_plan_id=2, now=NOW)

    [renewed] = created
    assert old.scheduled_plan_id is None
    assert (renewed.plan_id, renewed.scheduled_plan_id) == (3, 2)
    assert (response.id, response.plan_name, response.scheduled_plan_id) == (renewed.id, "Premium", 2)
    db.commit.assert_called_once_with()


def test_upgrade_after_the_term_ended_does_not_stretch_the_old_term(monkeypatch):
    db = MagicMock(spec=Session)
    standard, premium = make_plan(), make_plan(**PREMIUM_ANNUAL)
    old = ended_term(scheduled_plan_id=4)   # a change to annual Standard was waiting
    db.get.return_value = make_plan(**STANDARD_ANNUAL)
    created = patch_rollover(monkeypatch, make_user(), old, standard, plans=[premium])

    response = svc.change_subscription_plan(db, user_id=42, new_plan_id=5, now=NOW)

    renewed, upgraded = created
    assert (old.status_id, old.end_date) == (SubscriptionStatusEnum.EXPIRED.database_id, ENDED)
    # The scheduled change took effect when the old term ended; the upgrade then replaces that term
    assert (renewed.plan_id, renewed.start_date) == (4, ENDED)
    assert (renewed.status_id, renewed.end_date) == (SubscriptionStatusEnum.CANCELLED.database_id, NOW)
    assert (upgraded.plan_id, upgraded.start_date, response.id) == (5, NOW, upgraded.id)


def test_resume_after_a_cancelled_term_ended_is_too_late(monkeypatch):
    db = MagicMock(spec=Session)
    old = ended_term(cancelled_at=ENDED - timedelta(days=3))
    created = patch_rollover(monkeypatch, make_user(), old, make_plan())
    db.scalar.return_value = ENDED

    with pytest.raises(HTTPException) as exc_info:
        svc.resume_subscription(db, user_id=42, subscription_id=100, now=NOW)

    # The cancellation already took effect: the student is on Free, and the cancelled term stays cancelled
    assert exc_info.value.status_code == status.HTTP_409_CONFLICT
    assert "moved to a new term" in exc_info.value.detail
    [free] = created
    assert free.plan_id == 1
    assert (old.status_id, old.cancelled_at) == (SubscriptionStatusEnum.CANCELLED.database_id, ENDED - timedelta(days=3))


@pytest.mark.parametrize(("cancelled_at", "ended_as"), [
    (None, SubscriptionStatusEnum.EXPIRED),
    (ENDED - timedelta(days=3), SubscriptionStatusEnum.CANCELLED),
])
def test_ending_a_term_that_already_ran_out_keeps_its_end_date(cancelled_at, ended_as):
    # e.g. an admin deactivates the account before the worker has closed the term
    term = ended_term(cancelled_at=cancelled_at)

    svc.cancel_subscription_row(term, cancelled_at=NOW)

    assert (term.status_id, term.end_date, term.cancelled_at) == (ended_as.database_id, ENDED, cancelled_at)


def test_catch_up_does_nothing_while_the_term_is_current(monkeypatch):
    db = MagicMock(spec=Session)
    lock = Mock()
    monkeypatch.setattr(svc, "find_active_subscription_with_plan", lambda db, user_id, for_update: (make_subscription(), make_plan()))
    monkeypatch.setattr(svc, "lock_user_for_subscription_management", lock)

    svc.catch_up_ended_term(db, user_id=42, now=NOW)

    lock.assert_not_called()
    db.commit.assert_not_called()


def test_catch_up_rolls_over_an_ended_term_and_commits(monkeypatch):
    db = MagicMock(spec=Session)
    db.info = {}
    old = ended_term()
    created = patch_rollover(monkeypatch, make_user(), old, make_plan())

    svc.catch_up_ended_term(db, user_id=42, now=NOW)

    assert old.status_id == SubscriptionStatusEnum.EXPIRED.database_id
    assert len(created) == 1
    db.commit.assert_called_once_with()


@pytest.mark.parametrize("user", [make_user(is_active=False), make_user(role=UserRoleEnum.TEACHER)])
def test_catch_up_leaves_ineligible_users_to_the_worker(monkeypatch, user):
    # The worker ends their subscription; it must not be renewed
    db = MagicMock(spec=Session)
    old = ended_term()
    created = patch_rollover(monkeypatch, user, old, make_plan())

    svc.catch_up_ended_term(db, user_id=42, now=NOW)

    assert created == []
    assert old.status_id == SubscriptionStatusEnum.ACTIVE.database_id


def test_locked_active_subscription_is_reloaded():
    db = MagicMock(spec=Session)
    db.execute.return_value.all.return_value = []

    svc.find_active_subscription_with_plan(db, user_id=42, for_update=True)
    assert db.execute.call_args.args[0].get_execution_options()["populate_existing"] is True

    svc.find_active_subscription_with_plan(db, user_id=42, for_update=False)
    assert "populate_existing" not in db.execute.call_args.args[0].get_execution_options()