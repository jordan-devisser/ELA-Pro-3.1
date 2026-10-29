import asyncio
import logging

from sqlalchemy import select

from app.db.session import SessionLocal
from app.models.tables import Submissions
from app.schemas.submission import SubmissionStatusEnum
from app.services.submissions import (
    SubmissionAlreadyFinalizedError,
    SubmissionFinalizationNotFoundError,
    SubmissionNotExpiredError,
    finalize_timed_out_submission
)

logger = logging.getLogger("uvicorn.error")

POLL_INTERVAL_SECONDS = 30

def finalize_open_submissions() -> int:
    with SessionLocal() as db:
        submission_ids = db.scalars(
            select(Submissions.id)
            .where(Submissions.status == SubmissionStatusEnum.OPEN)
            .order_by(Submissions.id)
        ).all()

    finalized_count = 0

    for submission_id in submission_ids:
        try:
            with SessionLocal.begin() as db:
                finalize_timed_out_submission(
                    db,
                    submission_id=submission_id
                )

            finalized_count += 1
            logger.info(
                "Finalized timed-out submission %s",
                submission_id
            )

        except (
            SubmissionNotExpiredError,
            SubmissionAlreadyFinalizedError,
            SubmissionFinalizationNotFoundError
        ):
            continue

        except Exception:
            logger.exception(
                "Could not finalize submission %s",
                submission_id
            )

    return finalized_count

async def run_timeout_loop(stop_event: asyncio.Event) -> None:
    logger.info("Exam timeout worker started")

    while not stop_event.is_set():
        try:
            await asyncio.to_thread(finalize_open_submissions)
        except Exception:
            logger.exception("Exam timeout scan failed")

        try:
            await asyncio.wait_for(
                stop_event.wait(),
                timeout=POLL_INTERVAL_SECONDS
            )

        except TimeoutError:
            pass

    logger.info("Exam timeout worker stopped")