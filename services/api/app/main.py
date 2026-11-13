import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import (
    admin_activity,
    admin_metrics,
    admin_users,
    auth,
    health,
    me,
    review_requests,
    student_subscriptions,
    submissions,
    teacher
)
from app.core.settings import get_settings
from app.workers.grading_jobs import run_grading_loop
from app.workers.submission_timeouts import run_timeout_loop
from app.workers.subscription_renewals import run_subscription_renewal_loop


PREFIX = "/api/v1"

# The first call to get_settings() will create the Settings object and read in all env variables
# Subsequent calls from across the backend will get the cached version to avoid repeating this work.
settings = get_settings()

@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.environment == "test":
        yield
        return

    stop_event = asyncio.Event()
    worker_tasks = [
        asyncio.create_task(run_timeout_loop(stop_event)),
        asyncio.create_task(run_grading_loop(stop_event)),
        asyncio.create_task(run_subscription_renewal_loop(stop_event))
    ]

    try:
        yield
    finally:
        stop_event.set()
        await asyncio.gather(*worker_tasks)

app = FastAPI(
    title="ELA Pro API",
    version="0.1.0",
    lifespan=lifespan
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"]
)

app.include_router(auth.router, prefix=PREFIX)
app.include_router(me.router, prefix=PREFIX)
app.include_router(health.router, prefix=PREFIX)
app.include_router(submissions.router, prefix=PREFIX)
app.include_router(student_subscriptions.router, prefix=PREFIX)
app.include_router(admin_users.router, prefix=PREFIX)
app.include_router(admin_users.subscription_plans_router, prefix=PREFIX)
app.include_router(review_requests.router, prefix=PREFIX)
app.include_router(teacher.router, prefix=PREFIX)
app.include_router(admin_activity.router, prefix=PREFIX)
app.include_router(admin_metrics.router, prefix=PREFIX)