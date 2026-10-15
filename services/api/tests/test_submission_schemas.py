from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from app.schemas.submission import (
    ESSAY_MAX_CHARS,
    ExamType,
    SubmissionBeginRequest,
    SubmissionDraftAutosaveRequest,
    SubmissionDraftAutosaveResponse,
    SubmissionExamResponse,
    SubmissionFinalDraftRequest,
    SubmissionFinalizeResponse,
    SubmissionFinalizedTaskResponse,
    SubmissionSubmitRequest,
    SubmissionTaskDraftResponse,
)

NOW = datetime(2026, 10, 15, tzinfo=timezone.utc)


@pytest.mark.parametrize("raw, expected", [
    (" Academic ", ExamType.academic),
    ("GENERAL", ExamType.general),
    (ExamType.academic, ExamType.academic),
])
def test_exam_type_normalization(raw, expected):
    assert SubmissionBeginRequest(exam_type=raw).exam_type == expected


@pytest.mark.parametrize("raw", ["", "IELTS", None, 123])
def test_invalid_exam_type(raw):
    with pytest.raises(ValidationError):
        SubmissionBeginRequest(exam_type=raw)


def test_autosave_requires_timezone_and_normalizes_to_utc():
    local = NOW.astimezone(timezone(timedelta(hours=10)))
    request = SubmissionDraftAutosaveRequest(
        base_server_saved_at=local.isoformat(),
    )

    assert request.base_server_saved_at == NOW
    assert request.base_server_saved_at.utcoffset() == timedelta(0)
    assert request.draft_text == ""

    with pytest.raises(ValidationError, match="must include a timezone"):
        SubmissionDraftAutosaveRequest(
            base_server_saved_at=NOW.replace(tzinfo=None),
        )


@pytest.mark.parametrize("model, extra", [
    (SubmissionDraftAutosaveRequest, {"base_server_saved_at": NOW}),
    (SubmissionFinalDraftRequest, {"task_id": 11}),
    (SubmissionTaskDraftResponse, {
        "task_id": 11,
        "task_type_id": 1,
        "task_type_name": "Academic Task 1",
        "task_number": 1,
        "instruction": "Write an essay",
        "min_words": 150,
        "word_count": 0,
        "server_saved_at": NOW,
    }),
])
def test_draft_length_boundary_and_empty_default(model, extra):
    assert model(**extra).draft_text == ""

    maximum = model(draft_text="x" * ESSAY_MAX_CHARS, **extra)
    assert len(maximum.draft_text) == ESSAY_MAX_CHARS

    with pytest.raises(ValidationError):
        model(draft_text="x" * (ESSAY_MAX_CHARS + 1), **extra)


@pytest.mark.parametrize("task_ids", [
    [],
    [11],
    [11, 22, 33],
    [11, 11],
])
def test_submit_requires_exactly_two_distinct_tasks(task_ids):
    with pytest.raises(ValidationError):
        SubmissionSubmitRequest(
            drafts=[{"task_id": task_id} for task_id in task_ids],
        )


def test_submit_accepts_two_drafts_with_empty_text():
    request = SubmissionSubmitRequest(
        drafts=[{"task_id": 11}, {"task_id": 22}],
    )

    assert [draft.draft_text for draft in request.drafts] == ["", ""]


@pytest.mark.parametrize("model, data", [
    (SubmissionDraftAutosaveResponse, {
        "submission_id": 100,
        "task_id": 11,
        "server_saved_at": NOW,
    }),
    (SubmissionFinalizedTaskResponse, {
        "task_id": 11,
        "response_id": 1,
        "grading_job_id": 2,
    }),
    (SubmissionTaskDraftResponse, {
        "task_id": 11,
        "task_type_id": 1,
        "task_type_name": "Academic Task 1",
        "task_number": 1,
        "instruction": "Write",
        "min_words": 150,
        "server_saved_at": NOW,
    }),
])
def test_response_word_counts_cannot_be_negative(model, data):
    assert model(word_count=0, **data).word_count == 0

    with pytest.raises(ValidationError):
        model(word_count=-1, **data)


def test_exam_response_requires_positive_duration():
    task = dict(
        task_id=11,
        task_type_id=1,
        task_type_name="Academic Task 1",
        task_number=1,
        instruction="Write",
        min_words=150,
        word_count=0,
        server_saved_at=NOW,
    )
    data = dict(
        submission_id=100,
        started_at=NOW,
        ends_at=NOW,
        task_1=task,
        task_2={**task, "task_id": 22},
    )

    assert SubmissionExamResponse(
        duration_seconds=1, **data,
    ).duration_seconds == 1

    for invalid in (0, -1):
        with pytest.raises(ValidationError):
            SubmissionExamResponse(duration_seconds=invalid, **data)


@pytest.mark.parametrize("reason", ["student_submitted", "timed_out"])
def test_finalization_reason_serialization(reason):
    response = SubmissionFinalizeResponse(
        submission_id=100,
        submitted_at=NOW,
        finalization_reason=reason,
        responses=[],
    )

    assert response.model_dump(mode="json")["finalization_reason"] == reason

    with pytest.raises(ValidationError):
        SubmissionFinalizeResponse(
            submission_id=100,
            submitted_at=NOW,
            finalization_reason="invalid",
            responses=[],
        )