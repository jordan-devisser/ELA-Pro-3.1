import asyncio
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, Mock, call

import pytest
from sqlalchemy.dialects import postgresql

import app.main as main
import app.workers.submission_timeouts as worker
from app.services.submissions import (
    SubmissionAlreadyFinalizedError,
    SubmissionFinalizationNotFoundError,
    SubmissionNotExpiredError,
)

NOW = datetime(2026, 10, 15, tzinfo=timezone.utc)


@pytest.mark.parametrize("empty", [False, True])
def test_scan_isolates_transactions_and_continues_after_errors(
    monkeypatch, empty,
):
    factory = MagicMock()
    scan_db = factory.return_value.__enter__.return_value
    ids = [] if empty else [10, 20, 30, 40, 50, 60]
    scan_db.scalars.return_value.all.return_value = ids

    contexts = [MagicMock() for _ in ids]
    factory.begin.side_effect = contexts
    monkeypatch.setattr(worker, "SessionLocal", factory)

    finalize = Mock(side_effect=[
        None,
        SubmissionNotExpiredError(NOW),
        SubmissionAlreadyFinalizedError(NOW),
        SubmissionFinalizationNotFoundError(),
        RuntimeError("broken exam"),
        None,
    ])
    monkeypatch.setattr(
        worker, "finalize_timed_out_submission", finalize,
    )
    logger = Mock()
    monkeypatch.setattr(worker, "logger", logger)

    assert worker.finalize_open_submissions() == (
        0 if empty else 2
    )

    assert factory.begin.call_count == len(ids)
    assert finalize.call_args_list == [
        call(
            context.__enter__.return_value,
            submission_id=submission_id,
        )
        for context, submission_id in zip(contexts, ids)
    ]

    statement = scan_db.scalars.call_args.args[0]
    sql = str(statement.compile(
        dialect=postgresql.dialect(),
        compile_kwargs={"literal_binds": True},
    ))
    assert "submissions.status = 'open'" in sql

    if empty:
        logger.exception.assert_not_called()
    else:
        assert contexts[0].__exit__.call_args.args == (
            None, None, None,
        )
        assert (
            contexts[4].__exit__.call_args.args[0]
            is RuntimeError
        )
        assert logger.exception.call_count == 1
        assert logger.info.call_count == 2


def test_scan_database_failure_propagates_to_loop(monkeypatch):
    factory = MagicMock()
    factory.return_value.__enter__.return_value.scalars.side_effect = (
        RuntimeError("db down")
    )
    monkeypatch.setattr(worker, "SessionLocal", factory)

    with pytest.raises(RuntimeError, match="db down"):
        worker.finalize_open_submissions()

    factory.begin.assert_not_called()


@pytest.mark.parametrize("scan_fails", [False, True])
def test_loop_retries_after_poll_timeout_and_scan_failure(
    monkeypatch, scan_fails,
):
    scan = AsyncMock(side_effect=[
        RuntimeError("db down") if scan_fails else 0,
        0,
    ])
    monkeypatch.setattr(worker.asyncio, "to_thread", scan)
    logger = Mock()
    monkeypatch.setattr(worker, "logger", logger)
    monkeypatch.setattr(worker, "POLL_INTERVAL_SECONDS", 0)

    async def exercise():
        class StopAfterTwoTimeouts:
            checks = 0

            def is_set(self):
                self.checks += 1
                return self.checks > 2

            async def wait(self):
                await asyncio.Event().wait()

        stop = StopAfterTwoTimeouts()
        await worker.run_timeout_loop(stop)
        assert stop.checks == 3

    asyncio.run(exercise())

    assert scan.await_args_list == [
        call(worker.finalize_open_submissions),
        call(worker.finalize_open_submissions),
    ]
    assert logger.exception.call_count == int(scan_fails)


def test_loop_does_not_scan_after_stop(monkeypatch):
    scan = AsyncMock()
    monkeypatch.setattr(worker.asyncio, "to_thread", scan)

    async def exercise():
        stop = asyncio.Event()
        stop.set()
        await worker.run_timeout_loop(stop)

    asyncio.run(exercise())

    scan.assert_not_awaited()


def test_lifespan_skips_worker_in_test_environment(monkeypatch):
    run = AsyncMock()
    run_grading = AsyncMock()
    run_subscriptions = AsyncMock()
    monkeypatch.setattr(main.settings, "environment", "test")
    monkeypatch.setattr(main, "run_timeout_loop", run)
    monkeypatch.setattr(main, "run_grading_loop", run_grading)
    monkeypatch.setattr(
        main,
        "run_subscription_renewal_loop",
        run_subscriptions,
    )

    async def exercise():
        async with main.lifespan(main.app):
            pass

    asyncio.run(exercise())

    run.assert_not_called()
    run_grading.assert_not_called()
    run_subscriptions.assert_not_called()


@pytest.mark.parametrize("body_fails", [False, True])
def test_lifespan_starts_worker_and_waits_for_shutdown(
    monkeypatch, body_fails,
):
    monkeypatch.setattr(main.settings, "environment", "local")

    async def exercise():
        started = asyncio.Event()
        finished = asyncio.Event()

        async def run(stop):
            started.set()
            await stop.wait()
            finished.set()

        monkeypatch.setattr(main, "run_timeout_loop", run)
        monkeypatch.setattr(main, "run_grading_loop", run)
        monkeypatch.setattr(
            main,
            "run_subscription_renewal_loop",
            run,
        )

        async def use_app():
            async with main.lifespan(main.app):
                await started.wait()
                assert not finished.is_set()

                if body_fails:
                    raise RuntimeError("application failure")

        if body_fails:
            with pytest.raises(
                RuntimeError, match="application failure",
            ):
                await use_app()
        else:
            await use_app()

        assert finished.is_set()

    asyncio.run(exercise())
