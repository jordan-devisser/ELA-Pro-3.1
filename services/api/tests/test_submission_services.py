from datetime import datetime, timedelta, timezone
from itertools import count
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, Mock

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session

import app.services.submissions as svc
from app.services.subscription_usage import QuotaExceededError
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
    # The plan's exam allowance is tested in test_subscription_usage.py
    result.check_allowance = Mock()
    monkeypatch.setattr(svc, "check_exam_allowance", result.check_allowance)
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


def test_begin_checks_exam_allowance_after_open_exam_check(state):
    state.db.scalar.side_effect = [None, *state.tasks]

    svc.begin_submission_for_student(state.db, student_id=42, exam_type=ExamType.academic)

    state.check_allowance.assert_called_once_with(state.db, student_id=42)


def test_begin_over_allowance_creates_nothing(state):
    state.db.scalar.side_effect = [None, *state.tasks]
    state.check_allowance.side_effect = QuotaExceededError(quota="submissions", used=2, limit=2, resets_at=START)

    with pytest.raises(QuotaExceededError):
        svc.begin_submission_for_student(state.db, student_id=42, exam_type=ExamType.academic)

    assert state.added == []


def test_begin_with_open_exam_does_not_check_allowance(state):
    state.db.scalar.return_value = 99

    with pytest.raises(svc.SubmissionAlreadyInProgressError):
        svc.begin_submission_for_student(state.db, student_id=42, exam_type=ExamType.academic)

    state.check_allowance.assert_not_called()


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