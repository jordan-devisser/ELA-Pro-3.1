import asyncio
from unittest.mock import AsyncMock, MagicMock, Mock, call

import pytest
from sqlalchemy.dialects import postgresql

import app.workers.subscription_renewals as worker
from app.services.subscriptions import SubscriptionReconciliationResult


def test_scan_reconciles_users_in_separate_transactions(monkeypatch):
    factory = MagicMock()
    scan_context = factory.return_value.__enter__.return_value
    scan_context.scalars.return_value.all.return_value = [10, 20, 30]
    transaction_contexts = [MagicMock() for _ in range(3)]
    factory.begin.side_effect = transaction_contexts
    monkeypatch.setattr(worker, "SessionLocal", factory)

    reconcile = Mock(
        side_effect=[
            SubscriptionReconciliationResult(created_free=True),
            SubscriptionReconciliationResult(renewed_periods=3),
            SubscriptionReconciliationResult(
                cancelled_ineligible_subscription=True
            ),
        ]
    )
    monkeypatch.setattr(worker, "reconcile_user_subscription", reconcile)
    logger = Mock()
    monkeypatch.setattr(worker, "logger", logger)

    assert worker.reconcile_subscriptions() == (1, 3, 1)

    assert factory.begin.call_count == 3
    assert [entry.kwargs["user_id"] for entry in reconcile.call_args_list] == [
        10,
        20,
        30,
    ]
    assert all(entry.kwargs["now"].tzinfo is not None for entry in reconcile.call_args_list)
    assert [entry.args[0] for entry in reconcile.call_args_list] == [
        context.__enter__.return_value
        for context in transaction_contexts
    ]
    assert logger.info.call_count == 3

    statement = scan_context.scalars.call_args.args[0]
    sql = str(
        statement.compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )
    )
    assert "users.role_id = 1" in sql
    assert "users.is_active IS true" in sql
    assert "subscriptions.status_id = 1" in sql


def test_scan_continues_after_one_user_fails(monkeypatch):
    factory = MagicMock()
    scan_context = factory.return_value.__enter__.return_value
    scan_context.scalars.return_value.all.return_value = [10, 20]
    transaction_contexts = [MagicMock(), MagicMock()]
    factory.begin.side_effect = transaction_contexts
    monkeypatch.setattr(worker, "SessionLocal", factory)

    reconcile = Mock(
        side_effect=[
            RuntimeError("broken subscription"),
            SubscriptionReconciliationResult(renewed_periods=1),
        ]
    )
    monkeypatch.setattr(worker, "reconcile_user_subscription", reconcile)
    logger = Mock()
    monkeypatch.setattr(worker, "logger", logger)

    assert worker.reconcile_subscriptions() == (0, 1, 0)
    assert reconcile.call_count == 2
    logger.exception.assert_called_once_with(
        "Could not reconcile subscription for user ID: 10"
    )
    assert transaction_contexts[0].__exit__.call_args.args[0] is RuntimeError
    assert transaction_contexts[1].__exit__.call_args.args == (None, None, None)


def test_scan_database_failure_propagates(monkeypatch):
    factory = MagicMock()
    factory.return_value.__enter__.return_value.scalars.side_effect = RuntimeError(
        "db unavailable"
    )
    monkeypatch.setattr(worker, "SessionLocal", factory)

    with pytest.raises(RuntimeError, match="db unavailable"):
        worker.reconcile_subscriptions()

    factory.begin.assert_not_called()


@pytest.mark.parametrize("scan_fails", [False, True])
def test_loop_retries_after_timeout_and_scan_failure(monkeypatch, scan_fails):
    scan = AsyncMock(
        side_effect=[
            RuntimeError("db unavailable") if scan_fails else (0, 0, 0),
            (0, 0, 0),
        ]
    )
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
        await worker.run_subscription_renewal_loop(stop)
        assert stop.checks == 3

    asyncio.run(exercise())

    assert scan.await_args_list == [
        call(worker.reconcile_subscriptions),
        call(worker.reconcile_subscriptions),
    ]
    assert logger.exception.call_count == int(scan_fails)


def test_loop_does_not_scan_after_stop(monkeypatch):
    scan = AsyncMock()
    monkeypatch.setattr(worker.asyncio, "to_thread", scan)

    async def exercise():
        stop = asyncio.Event()
        stop.set()
        await worker.run_subscription_renewal_loop(stop)

    asyncio.run(exercise())
    scan.assert_not_awaited()
