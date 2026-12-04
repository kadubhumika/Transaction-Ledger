import logging
from datetime import datetime

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy import select

from backend.database import SessionLocal
from backend.models import ScheduledPayment
from backend.transfer_core import TransferError, transfer_in_txn

log = logging.getLogger("ledger.scheduler")

scheduler = AsyncIOScheduler()

BATCH_SIZE = 100


def _run_one(payment_id: int) -> str:
    """Process ONE due payment in ONE transaction:
    lock the payment row -> move the money -> mark it completed -> commit.
    Returns "completed" | "failed" | "skipped" | "error"."""

    db = SessionLocal()

    try:
        # FOR UPDATE SKIP LOCKED: if another worker is already processing this
        # payment we skip it instead of waiting; if it has already finished, the
        # status filter no longer matches. Either way it runs exactly once.
        payment = db.execute(
            select(ScheduledPayment)
            .where(
                ScheduledPayment.id == payment_id,
                ScheduledPayment.status == "pending"
            )
            .with_for_update(skip_locked=True)
        ).scalar_one_or_none()

        if payment is None:
            db.rollback()
            return "skipped"

        try:
            # payment.amount is a Decimal straight from NUMERIC(18,2). (Money used
            # to be a float here, so cents had to be rejected: "whole number".)
            transfer_in_txn(
                db,
                sender_email=payment.sender_email,
                receiver_email=payment.receiver_email,
                amount=payment.amount,
                category=payment.category,
                note=payment.note,
                check_fraud=False,
            )

            # money moved + status change commit TOGETHER
            payment.status = "completed"
            db.commit()
            print(f" Payment {payment_id} completed")
            return "completed"

        except TransferError as e:
            db.rollback()
            reason = e.payload.get("error") or e.payload.get("status")
            print(f" Payment {payment_id} failed: {reason}")

            db.execute(
                ScheduledPayment.__table__.update()
                .where(
                    ScheduledPayment.id == payment_id,
                    ScheduledPayment.status == "pending"
                )
                .values(status="failed")
            )
            db.commit()
            return "failed"

    except Exception:
        db.rollback()
        # status stays "pending", so it is retried on the next tick
        log.exception("scheduled payment %s crashed; will retry", payment_id)
        return "error"

    finally:
        db.close()


def execute_scheduled_payments() -> dict:

    summary = {"completed": 0, "failed": 0, "skipped": 0, "error": 0}

    db = SessionLocal()

    try:
        # scheduled_time is stored as naive UTC (see scheduled_service), so it
        # must be compared with UTC. The old code used datetime.now(), i.e. the
        # SERVER'S LOCAL time: on an IST machine every payment due within the next
        # 5.5 hours ran immediately. (Render runs in UTC, so it only showed locally.)
        due_ids = db.execute(
            select(ScheduledPayment.id)
            .where(
                ScheduledPayment.status == "pending",
                ScheduledPayment.scheduled_time <= datetime.utcnow()
            )
            .order_by(ScheduledPayment.id)
            .limit(BATCH_SIZE)
        ).scalars().all()

    finally:
        db.close()

    for payment_id in due_ids:
        summary[_run_one(payment_id)] += 1

    if due_ids:
        print(f"🔥 Scheduler: {summary}")

    return summary


async def start_scheduler():
    scheduler.add_job(
        execute_scheduled_payments,
        "interval",
        seconds=10,
        max_instances=1,   # never overlap with a still-running tick
        coalesce=True
    )
    scheduler.start()
    print("🔥 Scheduler started!")
