import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, MagicMock, Mock

import pytest

import app.workers.grading_jobs as worker
from app.core.gemini import GeminiError
from app.core.prompts import PromptError
from app.services.grading import ClaimedGradingJob, GradingJobLostError, GradingRequest

NOW = datetime(2026, 10, 17, tzinfo=timezone.utc)
CLAIMED = ClaimedGradingJob(job_id=7, response_id=70, attempt_count=1)
REQUEST = GradingRequest(
    job_id=7, response_id=70, response_text="An essay.", task_number=2, word_count=260, distinct_word_count=140,
    system_prompt="system prompt", student_prompt="student prompt",
)
SAVED = NS(job_id=7, overall_band="6.5", annotation_count=3, dropped_quotes=())


@pytest.fixture
def mocks(monkeypatch):
    factory = MagicMock()
    monkeypatch.setattr(worker, "SessionLocal", factory)
    monkeypatch.setattr(worker, "_now", lambda: NOW)

    result = NS(
        factory=factory,
        claim=Mock(return_value=CLAIMED),
        build=Mock(return_value=REQUEST),
        request_grade=Mock(return_value="gemini grade"),
        blank_grade=Mock(return_value="blank grade"),
        minimal_grade=Mock(return_value="minimal grade"),
        apply_rule=Mock(side_effect=lambda grade, rule: f"{grade} after {rule}"),
        rule=Mock(return_value="length rule"),
        save=Mock(return_value=SAVED),
        record=Mock(return_value="pending"),
    )
    monkeypatch.setattr(worker, "claim_next_grading_job", result.claim)
    monkeypatch.setattr(worker, "build_grading_request", result.build)
    monkeypatch.setattr(worker, "request_grade", result.request_grade)
    monkeypatch.setattr(worker, "build_blank_response_grade", result.blank_grade)
    monkeypatch.setattr(worker, "build_minimal_response_grade", result.minimal_grade)
    monkeypatch.setattr(worker, "apply_length_rule", result.apply_rule)
    monkeypatch.setattr(worker, "length_rule", result.rule)
    monkeypatch.setattr(worker, "save_grading_result", result.save)
    monkeypatch.setattr(worker, "record_grading_failure", result.record)
    monkeypatch.setattr(worker, "logger", Mock())
    return result


def test_returns_false_when_no_job_is_due(mocks):
    mocks.claim.return_value = None

    assert worker.grade_next_job() is False
    mocks.request_grade.assert_not_called()


def test_grades_job_and_saves_result(mocks):
    assert worker.grade_next_job() is True

    mocks.request_grade.assert_called_once_with("system prompt", "student prompt")
    mocks.rule.assert_called_once_with(2, 260)
    assert mocks.save.call_args.kwargs == {
        "job_id": 7, "worker_id": worker.WORKER_ID, "grade": "gemini grade after length rule",
        "response_text": "An essay.", "now": NOW,
    }
    mocks.record.assert_not_called()

    # Claim and save each run in their own transaction
    assert mocks.factory.begin.call_count == 2


def test_blank_response_skips_gemini(mocks):
    mocks.build.return_value = GradingRequest(**{**REQUEST.__dict__, "response_text": "", "word_count": 0})

    assert worker.grade_next_job() is True

    mocks.request_grade.assert_not_called()
    assert mocks.save.call_args.kwargs["grade"] == "blank grade"


@pytest.mark.parametrize("word_count, distinct", [(20, 18), (7000, 1)])
def test_minimal_response_skips_gemini(mocks, word_count, distinct):
    # 20 words or fewer, or the same few words repeated (e.g. "test" pasted 7000 times)
    mocks.build.return_value = GradingRequest(**{**REQUEST.__dict__, "word_count": word_count, "distinct_word_count": distinct})

    assert worker.grade_next_job() is True

    mocks.request_grade.assert_not_called()
    mocks.minimal_grade.assert_called_once_with(word_count)
    assert mocks.save.call_args.kwargs["grade"] == "minimal grade"


@pytest.mark.parametrize("retryable", [True, False])
def test_gemini_error_is_recorded_as_failure(mocks, retryable):
    mocks.request_grade.side_effect = GeminiError("Gemini API error 503: busy", retryable=retryable)

    assert worker.grade_next_job() is True

    mocks.save.assert_not_called()
    assert mocks.record.call_args.kwargs == {
        "job_id": 7, "worker_id": worker.WORKER_ID, "error": "Gemini API error 503: busy",
        "retryable": retryable, "now": NOW,
    }


def test_prompt_error_closes_job_without_calling_gemini(mocks):
    mocks.build.side_effect = PromptError("No band descriptors have been set up for Task 1")

    assert worker.grade_next_job() is True

    mocks.request_grade.assert_not_called()
    assert mocks.record.call_args.kwargs["retryable"] is False
    # Recorded inside the claim transaction, so only one transaction is opened
    assert mocks.factory.begin.call_count == 1


def test_lost_job_is_discarded_without_recording_failure(mocks):
    mocks.save.side_effect = GradingJobLostError()

    assert worker.grade_next_job() is True

    mocks.record.assert_not_called()


def test_unexpected_save_error_is_recorded_as_retryable(mocks):
    mocks.save.side_effect = RuntimeError("database hiccup with essay text")

    assert worker.grade_next_job() is True

    assert mocks.record.call_args.kwargs["error"] == "Unexpected error: RuntimeError"
    assert mocks.record.call_args.kwargs["retryable"] is True


def test_failure_on_lost_job_is_logged_not_raised(mocks):
    mocks.request_grade.side_effect = GeminiError("Gemini API error 503: busy", retryable=True)
    mocks.record.side_effect = GradingJobLostError()

    assert worker.grade_next_job() is True


def test_loop_goes_straight_to_next_job_and_waits_when_idle(monkeypatch):
    grade = AsyncMock(side_effect=[True, True, False])
    monkeypatch.setattr(worker.asyncio, "to_thread", grade)
    monkeypatch.setattr(worker, "logger", Mock())

    async def exercise():
        stop = asyncio.Event()
        waits = 0

        async def wait_for(awaitable, *, timeout):
            nonlocal waits
            assert timeout == worker.POLL_INTERVAL_SECONDS
            waits += 1
            stop.set()
            return await awaitable

        monkeypatch.setattr(worker.asyncio, "wait_for", wait_for)
        await worker.run_grading_loop(stop)
        assert waits == 1

    asyncio.run(exercise())

    assert grade.await_count == 3


def test_loop_survives_scan_failure(monkeypatch):
    grade = AsyncMock(side_effect=RuntimeError("db down"))
    monkeypatch.setattr(worker.asyncio, "to_thread", grade)
    logger = Mock()
    monkeypatch.setattr(worker, "logger", logger)

    async def exercise():
        stop = asyncio.Event()

        async def wait_for(awaitable, *, timeout):
            stop.set()
            return await awaitable

        monkeypatch.setattr(worker.asyncio, "wait_for", wait_for)
        await worker.run_grading_loop(stop)

    asyncio.run(exercise())

    assert logger.exception.call_count == 1