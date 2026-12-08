import logging
from datetime import datetime

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy import select

from backend.database import SessionLocal
from backend.models import ScheduledPayment
from backend.transfer_core import TransferError, transfer_in_txn

log = logging.getLogger("ledger.scheduler")

scheduler = AsyncIOScheduler()


def run_ledger_reconciliation():
    """Hourly audit of journal balance, bank balances and Redis cache."""
    from backend.reconciliation_service import reconcile
    db = SessionLocal()
    try:
        return reconcile(db, check_cache=True)
    except Exception:
        log.exception("ledger reconciliation job failed")
        return {"ok": False, "error": "reconciliation_failed"}
    finally:
        db.close()

BATCH_SIZE = 100


def _notify_scheduled(payment, sender_msg, receiver_msg):
    """Tell the users (and refresh their screens) after a scheduled payment runs."""
    try:
        from backend.websocket_pubsub import publish_notification
        publish_notification(payment.sender_email, sender_msg)
        if receiver_msg:
            publish_notification(payment.receiver_email, receiver_msg)
    except Exception:
        log.exception("scheduled payment notification failed")


def _run_one(payment_id: int) -> str:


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
                idempotency_key=f"scheduled-payment:{payment.id}",
            )

            # money moved + status change commit TOGETHER
            payment.status = "completed"
            db.commit()
            print(f" Payment {payment_id} completed")
            _notify_scheduled(payment, f"Scheduled payment of ₹{payment.amount} to {payment.receiver_email} was sent",
                              f"₹{payment.amount} received from {payment.sender_email} (scheduled payment)")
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
            _notify_scheduled(payment, f"Scheduled payment to {payment.receiver_email} failed: {reason}", None)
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
    if scheduler.running:
        return

    scheduler.add_job(
        execute_scheduled_payments,
        "interval",
        seconds=10,
        id="scheduled_payments",
        max_instances=1,
        coalesce=True,
        replace_existing=True,
    )

    scheduler.add_job(
        run_ledger_reconciliation,
        "interval",
        hours=1,
        id="ledger_reconciliation",
        max_instances=1,
        coalesce=True,
        replace_existing=True,
    )

    scheduler.start()
    log.info("Scheduler started")


def stop_scheduler():
    if scheduler.running:
        scheduler.shutdown(wait=False)
        log.info("Scheduler stopped")