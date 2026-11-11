from datetime import datetime, timedelta, timezone
from io import BytesIO
from unittest.mock import MagicMock
from zoneinfo import ZoneInfoNotFoundError

import pytest
from pypdf import PdfReader
from sqlalchemy.orm import Session

import app.services.admin_activity_reports as report_service
from app.schemas.admin_activity import (
    ActivityEvent,
    AuditAction,
    AuditedTable,
)
from app.services.admin_activity import (
    ActivityFilters,
    ActivityItem,
    ActivityUser,
)
from app.services.admin_activity_pdf import render_activity_report
from app.services.admin_activity_reports import (
    ActivityReportTooLarge,
    build_activity_report,
)


NOW = datetime(2026, 11, 11, 2, 0, tzinfo=timezone.utc)

ADMIN = ActivityUser(
    user_id=1,
    first_name="Erika",
    last_name="Admin",
    email="erika@example.com",
)
STUDENT = ActivityUser(
    user_id=42,
    first_name="Sam",
    last_name="Student",
    email="sam@example.com",
)


def activity_item(
    *,
    item_id: int,
    logged_at: datetime,
    event: ActivityEvent,
    actor: ActivityUser | None,
    subject: ActivityUser | None = STUDENT,
) -> ActivityItem:
    return ActivityItem(
        id=item_id,
        logged_at=logged_at,
        event=event,
        message="Test message",
        actor=actor,
        subject=subject,
        table=AuditedTable.SUBMISSIONS,
        action=AuditAction.UPDATE,
        record_id=100 + item_id,
        changed_fields=["status"],
    )


def test_build_report_groups_events_and_calculates_insights(
    monkeypatch,
):
    db = MagicMock(spec=Session)
    items = [
        activity_item(
            item_id=1,
            logged_at=NOW - timedelta(hours=2),
            event=ActivityEvent.EXAM_SUBMITTED,
            actor=STUDENT,
        ),
        activity_item(
            item_id=2,
            logged_at=NOW - timedelta(hours=1),
            event=ActivityEvent.EXAM_SUBMITTED,
            actor=STUDENT,
        ),
        activity_item(
            item_id=3,
            logged_at=NOW - timedelta(days=1),
            event=ActivityEvent.EXAM_AUTO_SUBMITTED,
            actor=None,
        ),
    ]

    count = MagicMock(return_value=3)
    iterator = MagicMock(return_value=iter(items))
    monkeypatch.setattr(report_service, "count_activity", count)
    monkeypatch.setattr(report_service, "iter_activity", iterator)

    report = build_activity_report(
        db,
        filters=ActivityFilters(
            since=NOW - timedelta(days=7),
            include_system=True,
        ),
        generated_by="Erika Admin",
        timezone_name="Australia/Brisbane",
        generated_at=NOW,
    )

    assert report.total_events == 3
    assert report.attributed_events == 2
    assert report.system_events == 1
    assert report.unique_actors == 1
    assert report.unique_subjects == 1

    assert [
        (group.event, group.count, round(group.percentage, 1))
        for group in report.event_counts
    ] == [
        (ActivityEvent.EXAM_SUBMITTED, 2, 66.7),
        (ActivityEvent.EXAM_AUTO_SUBMITTED, 1, 33.3),
    ]

    # An open-ended query is frozen at report generation time.
    snapshot_filters = iterator.call_args.args[1]
    assert snapshot_filters.until == NOW


def test_build_report_rejects_too_many_events(monkeypatch):
    db = MagicMock(spec=Session)
    monkeypatch.setattr(
        report_service,
        "count_activity",
        MagicMock(return_value=101),
    )

    with pytest.raises(ActivityReportTooLarge) as error:
        build_activity_report(
            db,
            filters=ActivityFilters(),
            generated_by="Erika Admin",
            timezone_name="UTC",
            generated_at=NOW,
            maximum_events=100,
        )

    assert error.value.matched == 101
    assert error.value.maximum == 100


def test_rendered_pdf_has_expected_content(monkeypatch):
    db = MagicMock(spec=Session)
    items = [
        activity_item(
            item_id=1,
            logged_at=NOW,
            event=ActivityEvent.EXAM_SUBMITTED,
            actor=STUDENT,
        ),
    ]

    monkeypatch.setattr(
        report_service,
        "count_activity",
        MagicMock(return_value=1),
    )
    monkeypatch.setattr(
        report_service,
        "iter_activity",
        MagicMock(return_value=iter(items)),
    )

    report = build_activity_report(
        db,
        filters=ActivityFilters(),
        generated_by="Erika Admin",
        timezone_name="UTC",
        generated_at=NOW,
    )

    pdf = render_activity_report(report)

    assert pdf.startswith(b"%PDF-")

    reader = PdfReader(BytesIO(pdf))
    text = "\n".join(
        page.extract_text() or ""
        for page in reader.pages
    )

    assert "Admin Activity Report" in text
    assert "Exam: Submitted" in text
    assert "Erika Admin" in text
    assert "Methodology" in text

def test_build_report_falls_back_to_utc_when_timezone_data_is_unavailable(
    monkeypatch,
):
    db = MagicMock(spec=Session)

    monkeypatch.setattr(
        report_service,
        "count_activity",
        MagicMock(return_value=0),
    )
    monkeypatch.setattr(
        report_service,
        "iter_activity",
        MagicMock(return_value=iter(())),
    )
    monkeypatch.setattr(
        report_service,
        "ZoneInfo",
        MagicMock(
            side_effect=ZoneInfoNotFoundError(
                "Timezone database unavailable"
            )
        ),
    )

    report = build_activity_report(
        db,
        filters=ActivityFilters(),
        generated_by="Erika Admin",
        timezone_name="Australia/Brisbane",
        generated_at=NOW,
    )

    assert report.timezone_name == "UTC"
    assert report.total_events == 0
    assert report.day_counts == ()