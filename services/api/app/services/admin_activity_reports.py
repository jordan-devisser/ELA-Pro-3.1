from collections import Counter
from dataclasses import dataclass, replace
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy.orm import Session

from app.schemas.admin_activity import ActivityEvent, AuditedTable
from app.services.admin_activity import (
    ActivityFilters,
    count_activity,
    iter_activity
)

MAX_REPORT_EVENTS = 50000
ACTIVITY_CLASSIFICATION_VERSION = "1"

class ActivityReportTooLarge(ValueError):
    def __init__(self, matched: int, maximum: int):
        self.matched = matched
        self.maximum = maximum
        super().__init__(f"Report matches {matched} events; maximum is {maximum}")

@dataclass(frozen=True)
class EventCount:
    event: ActivityEvent
    count: int
    percentage: float

@dataclass(frozen=True)
class ActorCount:
    actor_id: int
    name: str
    count: int

@dataclass(frozen=True)
class DayCount:
    day: date
    count: int

@dataclass(frozen=True)
class ActivityReport:
    generated_at: datetime
    generated_by: str
    timezone_name: str
    filters: ActivityFilters
    effective_until: datetime
    classification_version: str
    total_events: int
    attributed_events: int
    system_events: int
    unique_actors: int
    unique_subjects: int
    event_counts: tuple[EventCount, ...]
    top_actors: tuple[ActorCount, ...]
    day_counts: tuple[DayCount, ...]

def build_activity_report(
        db: Session,
        *,
        filters: ActivityFilters,
        generated_by: str,
        timezone_name: str,
        generated_at: datetime | None = None,
        maximum_events: int = MAX_REPORT_EVENTS,
        batch_size: int = 2000
) -> ActivityReport:
    generated_at = generated_at or datetime.now(timezone.utc)

    if generated_at.tzinfo is None or generated_at.utcoffset() is None:
        raise ValueError("generated_at must be timezone-aware")

    generated_at = generated_at.astimezone(timezone.utc)

    # Freeze open-ended reports at generation time in case new audit rows are added while batching
    if filters.until is None:
        effective_until = generated_at
    else:
        effective_until = min(filters.until, generated_at)

    snapshot_filters = replace(filters, until=effective_until)

    matching_rows = count_activity(db, snapshot_filters)
    if matching_rows > maximum_events:
        raise ActivityReportTooLarge(matching_rows, maximum_events)

    try:
        report_timezone = ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError:
        timezone_name = "UTC"
        report_timezone = ZoneInfo("UTC")

    event_counts: Counter[ActivityEvent] = Counter()
    actor_counts: Counter[int] = Counter()
    actor_names: dict[int, str] = {}
    subject_ids: set[int] = set()
    day_counts: Counter[date] = Counter()
    system_events = 0

    for item in iter_activity(
        db,
        snapshot_filters,
        batch_size=batch_size
    ):
        event_counts[item.event] +=1
        day_counts[item.logged_at.astimezone(report_timezone).date()] += 1

        if item.actor is None:
            system_events += 1
        else:
            actor_counts[item.actor.user_id] += 1
            actor_names[item.actor.user_id] = item.actor.name

        if item.subject is not None:
            subject_ids.add(item.subject.user_id)

    total_events = sum(event_counts.values())
    attributed_events = total_events - system_events

    grouped_events = tuple(
        EventCount(
            event=event,
            count=count,
            percentage=(count / total_events * 100) if total_events else 0.0
        )
        for event, count in sorted(
            event_counts.items(),
            key=lambda pair: (-pair[1], pair[0].value)
        )
    )

    top_actors = tuple(
        ActorCount(
            actor_id=actor_id,
            name=actor_names[actor_id],
            count=count
        )
        for actor_id, count in sorted(
            actor_counts.items(),
            key=lambda pair: (
                -pair[1],
                actor_names[pair[0]].casefold(),
                pair[0]
            )
        )[:10]
    )

    grouped_days = tuple(
        DayCount(day=day, count=count)
        for day, count in sorted(day_counts.items())
    )

    return ActivityReport(
        generated_at=generated_at,
        generated_by=generated_by,
        timezone_name=timezone_name,
        filters=filters,
        effective_until=effective_until,
        classification_version=ACTIVITY_CLASSIFICATION_VERSION,
        total_events=total_events,
        attributed_events=attributed_events,
        system_events=system_events,
        unique_actors=len(actor_counts),
        unique_subjects=len(subject_ids),
        event_counts=grouped_events,
        top_actors=top_actors,
        day_counts=grouped_days
    )