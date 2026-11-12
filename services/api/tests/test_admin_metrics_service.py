from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import MagicMock

from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session

import app.services.admin_metrics as service


NOW = datetime(2026, 11, 13, 12, tzinfo=timezone.utc)
WINDOW_START = datetime(
    2026,
    10,
    14,
    12,
    tzinfo=timezone.utc,
)


def compiled(statement) -> str:
    return " ".join(
        str(
            statement.compile(
                dialect=postgresql.dialect(),
                compile_kwargs={"literal_binds": True},
            )
        ).split()
    )


def query_result(*, rows=(), one=(0, 0)):
    result = MagicMock()
    result.all.return_value = list(rows)
    result.one.return_value = one
    return result


def test_monthly_series_uses_three_grouped_queries():
    october = datetime(
        2026,
        10,
        1,
        tzinfo=timezone.utc,
    )
    november = datetime(
        2026,
        11,
        1,
        tzinfo=timezone.utc,
    )
    db = MagicMock(spec=Session)
    db.execute.side_effect = [
        query_result(rows=[(october, 3)]),
        query_result(
            rows=[
                (october, Decimal("19.98")),
                (november, Decimal("29.99")),
            ]
        ),
        query_result(rows=[(november, 2)]),
    ]

    points = service._monthly_series(
        db,
        months=2,
        as_of=NOW,
    )

    assert db.execute.call_count == 3
    assert [
        (
            point.month.isoformat(),
            point.exam_active_students,
            point.mrr_aud,
            point.disputed_responses,
        )
        for point in points
    ] == [
        ("2026-10-01", 3, Decimal("19.98"), 0),
        ("2026-11-01", 0, Decimal("29.99"), 2),
    ]

    dispute_sql = compiled(
        db.execute.call_args_list[2].args[0]
    )
    assert (
        "count(DISTINCT review_requests.response_id)"
        in dispute_sql
    )
    assert "review_requests.status != 'cancelled'" in dispute_sql


def test_query_count_does_not_grow_with_months():
    def calls_for(months: int) -> int:
        db = MagicMock(spec=Session)
        db.scalar.return_value = 1
        db.execute.return_value.all.return_value = []
        db.execute.return_value.one.return_value = (2, 1)

        response = service.build_admin_dashboard_metrics(
            db,
            months=months,
            now=NOW,
        )

        assert len(response.series) == months
        return db.scalar.call_count + db.execute.call_count

    one_month_calls = calls_for(1)
    twenty_four_month_calls = calls_for(24)

    assert one_month_calls == twenty_four_month_calls
    assert twenty_four_month_calls <= 20


def test_empty_month_range_does_not_query_database():
    db = MagicMock(spec=Session)

    assert service._monthly_series(
        db,
        months=0,
        as_of=NOW,
    ) == []
    db.execute.assert_not_called()


def test_dispute_rate_uses_submitted_response_cohort(
    monkeypatch,
):
    db = MagicMock(spec=Session)
    db.execute.return_value.one.return_value = (4, 1)

    counts = service._submission_dispute_counts(
        db,
        start=WINDOW_START,
        end=NOW,
    )

    assert counts == (4, 1)
    statement = compiled(db.execute.call_args.args[0])
    assert "count(DISTINCT" in statement
    assert "submissions.submitted_at >=" in statement
    assert "submissions.submitted_at <" in statement
    assert "review_requests.status != 'cancelled'" in statement

    monkeypatch.setattr(
        service,
        "_count_submitted_exams",
        lambda *_args, **_kwargs: 4,
    )
    monkeypatch.setattr(
        service,
        "_count_submitting_students",
        lambda *_args, **_kwargs: 2,
    )
    monkeypatch.setattr(
        service,
        "_submission_dispute_counts",
        lambda *_args, **_kwargs: (4, 1),
    )
    monkeypatch.setattr(
        service,
        "_average_exam_completion_seconds",
        lambda *_args, **_kwargs: 60,
    )
    monkeypatch.setattr(
        service,
        "_average_latest_band",
        lambda *_args, **_kwargs: 6.5,
    )
    monkeypatch.setattr(
        service,
        "_resolution_rate",
        lambda *_args, **_kwargs: 50.0,
    )

    metrics = service._key_metrics(
        db,
        start=WINDOW_START,
        end=NOW,
        window_days=30,
    )

    assert metrics.dispute_rate_percent == 25.0


def test_average_band_uses_weighted_complete_exams():
    db = MagicMock(spec=Session)
    db.scalar.return_value = Decimal("5.0")

    value = service._average_latest_band(
        db,
        start=WINDOW_START,
        end=NOW,
    )

    assert value == 5.0
    statement = compiled(db.scalar.call_args.args[0])
    assert "task_types.task_number = 1" in statement
    assert "task_types.task_number = 2" in statement
    assert "task_1_band + 2 *" in statement
    assert "task_2_band" in statement
    assert "round(" in statement
    assert "task_1_band IS NOT NULL" in statement
    assert "task_2_band IS NOT NULL" in statement
    assert "submissions.submitted_at >=" in statement
    assert "results_overall.graded_at <" in statement
    assert "results_overall.graded_at >=" not in statement
