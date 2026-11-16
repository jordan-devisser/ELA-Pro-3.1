"""
The purpose of this file is to grade submitted writing in the background, one grading job at a time.

It follows the same pattern as the exam timeout worker (app/workers/submission_timeouts.py): run_grading_loop() is started by
the FastAPI app when it starts up (see lifespan() in app/main.py), and runs until the app shuts down. The database and Gemini
work is blocking, so each job is handed to a separate thread with asyncio.to_thread(), which keeps the API free to answer
requests in the meantime.

Each call to grade_next_job() does the following (see app/services/grading.py for the detail of each step):

1) Claim the next job that is due and build its prompts, in one short transaction
2) Ask Gemini for a grade, outside of any transaction, then apply the length penalty for writing under the minimum. Blank
   writing (band 0) and writing of 20 words or fewer, or 20 or fewer different words (band 1), skip Gemini. See
   app/core/grading_rules.py
3) Save the grade and mark the job 'succeeded', or record the failure so the job is retried or closed, in a second transaction

After grading a job, the loop immediately looks for another. When there is nothing to do, it waits POLL_INTERVAL_SECONDS.
"""

import asyncio
import logging
import os
import socket
from datetime import datetime, timezone

from app.core.gemini import GeminiError, request_grade
from app.core.grading_rules import (
    apply_length_rule,
    build_blank_response_grade,
    build_minimal_response_grade,
    is_minimal_response,
    length_rule
)
from app.core.prompts import PromptError
from app.db.session import SessionLocal
from app.services.grading import (
    GradingJobLostError,
    build_grading_request,
    claim_next_grading_job,
    record_grading_failure,
    save_grading_result
)

logger = logging.getLogger("uvicorn.error")

POLL_INTERVAL_SECONDS = 10

# Recorded in grading_jobs.locked_by so we can tell which copy of the API is working on a job
WORKER_ID = f"{socket.gethostname()}:{os.getpid()}"[:100]

def grade_next_job() -> bool:
    # Returns True if a job was found (whatever the outcome), or False if there was nothing to do
    with SessionLocal.begin() as db:
        claimed = claim_next_grading_job(db, worker_id=WORKER_ID, now=_now())

        if claimed is None:
            return False

        try:
            request = build_grading_request(db, claimed)
        except PromptError as exc:
            record_grading_failure(
                db,
                job_id=claimed.job_id,
                worker_id=WORKER_ID,
                error=str(exc),
                retryable=False,
                now=_now()
            )
            logger.error("Could not build prompts for grading job %s: %s", claimed.job_id, exc)
            return True

    try:
        if request.word_count == 0:
            grade = build_blank_response_grade()
        elif is_minimal_response(request.word_count, request.distinct_word_count):
            grade = build_minimal_response_grade(request.word_count)
        else:
            grade = request_grade(request.system_prompt, request.student_prompt)
            grade = apply_length_rule(grade, length_rule(request.task_number, request.word_count))

        with SessionLocal.begin() as db:
            saved = save_grading_result(
                db,
                job_id=request.job_id,
                worker_id=WORKER_ID,
                grade=grade,
                response_text=request.response_text,
                now=_now()
            )

    except GradingJobLostError:
        logger.warning("Grading job %s was reclaimed by another worker, discarding this result", request.job_id)
        return True

    except GeminiError as exc:
        _record_failure(request.job_id, str(exc), retryable=exc.retryable)
        return True

    except Exception as exc:
        logger.exception("Unexpected error while grading job %s", request.job_id)
        _record_failure(request.job_id, f"Unexpected error: {type(exc).__name__}", retryable=True)
        return True

    logger.info(
        "Graded job %s (response %s): overall band %s, %s annotation(s) saved, %s quote(s) not found",
        saved.job_id,
        request.response_id,
        saved.overall_band,
        saved.annotation_count,
        len(saved.dropped_quotes)
    )
    return True

def _record_failure(job_id: int, error: str, *, retryable: bool) -> None:
    try:
        with SessionLocal.begin() as db:
            status = record_grading_failure(
                db,
                job_id=job_id,
                worker_id=WORKER_ID,
                error=error,
                retryable=retryable,
                now=_now()
            )
        logger.warning("Grading job %s failed and is now '%s': %s", job_id, status, error)

    except GradingJobLostError:
        logger.warning("Grading job %s was reclaimed by another worker before its failure could be recorded", job_id)

def _now() -> datetime:
    return datetime.now(timezone.utc)

async def run_grading_loop(stop_event: asyncio.Event) -> None:
    logger.info("Grading worker started")

    while not stop_event.is_set():
        found_job = False

        try:
            found_job = await asyncio.to_thread(grade_next_job)
        except Exception:
            logger.exception("Grading scan failed")

        # Go straight on to the next job while there is work to do
        if found_job:
            continue

        try:
            await asyncio.wait_for(
                stop_event.wait(),
                timeout=POLL_INTERVAL_SECONDS
            )

        except TimeoutError:
            pass

    logger.info("Grading worker stopped")