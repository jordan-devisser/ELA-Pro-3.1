import asyncio
import logging
from datetime import datetime, timezone

from sqlalchemy import and_, or_, select

from app.db.session import SessionLocal
from app.models.tables import Subscriptions, Users
from app.schemas.me import (
    SubscriptionStatusEnum,
    UserRoleEnum
)
from app.services.subscriptions import reconcile_user_subscription

logger = logging.getLogger("uvicorn.error")

POLL_INTERVAL_SECONDS = 30

def reconcile_subscriptions() -> tuple[int, int, int]:
    active_subscription_exists = (
        select(Subscriptions.id)
        .where(
            Subscriptions.user_id == Users.id,
            Subscriptions.status_id == SubscriptionStatusEnum.ACTIVE.database_id
        )
        .exists()
    )

    with SessionLocal() as db:
        user_ids = db.scalars(
            select(Users.id)
            .where(
                or_(
                    and_(
                        Users.role_id == UserRoleEnum.STUDENT.database_id,
                        Users.is_active.is_(True)
                    ),
                    active_subscription_exists
                )
            )
            .order_by(Users.id)
        ).all()

        created_free_count = 0
        renewed_period_count = 0
        cancelled_ineligible_count = 0

        for user_id in user_ids:
            try:
                with SessionLocal.begin() as db:
                    result = reconcile_user_subscription(
                        db,
                        user_id=user_id,
                        now=datetime.now(timezone.utc)
                    )

                    if result.created_free:
                        created_free_count += 1
                        logger.info("Created default Free subscription for user ID: " + str(user_id))

                    if result.renewed_periods:
                        renewed_period_count += result.renewed_periods
                        logger.info("Renewed " + str(result.renewed_periods) + " for user ID " + str(user_id))

                    if result.cancelled_ineligible_subscription:
                        cancelled_ineligible_count += 1
                        logger.info("Cancelled subscription held by ineligible user, ID: " + str(user_id))

            except Exception:
                logger.exception("Could not reconcile subscription for user ID: " + str(user_id))

        return (
            created_free_count,
            renewed_period_count,
            cancelled_ineligible_count
        )

async def run_subscription_renewal_loop(
        stop_event: asyncio.Event
) -> None:
    logger.info("Subscription renewal worker started")

    while not stop_event.is_set():
        try:
            await asyncio.to_thread(reconcile_subscriptions)

        except Exception:
            logger.exception("Subscription reconciliation scan failed")

        try:
            await asyncio.wait_for(
                stop_event.wait(),
                timeout=POLL_INTERVAL_SECONDS
            )

        except TimeoutError:
            pass

    logger.info("Subscription renewal worker stopped")