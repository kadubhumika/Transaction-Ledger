import logging
from datetime import datetime, timedelta

from sqlalchemy import select

from backend.database import SessionLocal
from backend.recurring_models import RecurringPayment, RecurringPaymentOccurrence
from backend.recurring_service import advance_occurrence
from backend.transfer_core import TransferError, transfer_in_txn

log = logging.getLogger("ledger.recurring_scheduler")
BATCH_SIZE = 100


def _occurrence_key(payment_id: int, scheduled_for: datetime) -> str:
    # Same key is reused on every retry of this exact scheduled occurrence.
    return f"recurring:{payment_id}:{scheduled_for.isoformat()}"


def _record_failure(payment_id: int, scheduled_for: datetime, reason: str) -> str:
    db = SessionLocal()
    try:
        payment = db.execute(
            select(RecurringPayment)
            .where(RecurringPayment.id == payment_id)
            .with_for_update(skip_locked=True)
        ).scalar_one_or_none()
        if payment is None or payment.status != "ACTIVE":
            db.rollback()
            return "skipped"

        occurrence = db.execute(
            select(RecurringPaymentOccurrence)
            .where(
                RecurringPaymentOccurrence.recurring_payment_id == payment_id,
                RecurringPaymentOccurrence.scheduled_for == scheduled_for,
            )
            .with_for_update()
        ).scalar_one_or_none()

        if occurrence is None:
            occurrence = RecurringPaymentOccurrence(
                recurring_payment_id=payment_id,
                scheduled_for=scheduled_for,
                idempotency_key=_occurrence_key(payment_id, scheduled_for),
                status="RETRY",
                attempt_count=0,
            )
            db.add(occurrence)
            db.flush()

        occurrence.attempt_count += 1
        occurrence.last_error = reason[:2000]
        occurrence.completed_at = None

        if occurrence.attempt_count >= payment.max_attempts:
            occurrence.status = "FAILED"
            occurrence.next_retry_at = None
            payment.next_run_at = advance_occurrence(scheduled_for, payment.frequency)
            payment.updated_at = datetime.utcnow()
            result = "failed"
        else:
            occurrence.status = "RETRY"
            delay = payment.retry_delay_seconds * (2 ** (occurrence.attempt_count - 1))
            occurrence.next_retry_at = datetime.utcnow() + timedelta(seconds=min(delay, 86400))
            result = "retry"

        db.commit()
        return result
    except Exception:
        db.rollback()
        log.exception("Could not persist recurring payment failure: %s", payment_id)
        return "error"
    finally:
        db.close()


def _run_recurring_one(payment_id: int) -> str:
    db = SessionLocal()
    scheduled_for = None
    try:
        payment = db.execute(
            select(RecurringPayment)
            .where(
                RecurringPayment.id == payment_id,
                RecurringPayment.status == "ACTIVE",
            )
            .with_for_update(skip_locked=True)
        ).scalar_one_or_none()
        if payment is None:
            db.rollback()
            return "skipped"

        # Re-check after acquiring the row lock.
        # Another worker may already have processed this payment.
        now = datetime.utcnow()

        if payment.next_run_at is None or payment.next_run_at > now:
            db.rollback()
            return "skipped"

        scheduled_for = payment.next_run_at
        occurrence = db.execute(
            select(RecurringPaymentOccurrence)
            .where(
                RecurringPaymentOccurrence.recurring_payment_id == payment_id,
                RecurringPaymentOccurrence.scheduled_for == scheduled_for,
            )
            .with_for_update()
        ).scalar_one_or_none()

        now = datetime.utcnow()
        if occurrence:
            if occurrence.status in {"SUCCEEDED", "FAILED"}:
                db.rollback()
                return "skipped"
            if occurrence.next_retry_at and occurrence.next_retry_at > now:
                db.rollback()
                return "skipped"
        else:
            occurrence = RecurringPaymentOccurrence(
                recurring_payment_id=payment_id,
                scheduled_for=scheduled_for,
                idempotency_key=_occurrence_key(payment_id, scheduled_for),
                status="RETRY",
                attempt_count=0,
            )
            db.add(occurrence)
            db.flush()

        try:
            result = transfer_in_txn(
                db,
                sender_email=payment.sender_email,
                receiver_email=payment.receiver_email,
                amount=payment.amount,
                category=payment.category,
                note=payment.note,
                check_fraud=False,
                idempotency_key=occurrence.idempotency_key,
            )
            occurrence.status = "SUCCEEDED"
            occurrence.attempt_count += 1
            occurrence.transaction_id = result["transaction_id"]
            occurrence.next_retry_at = None
            occurrence.last_error = None
            occurrence.completed_at = datetime.utcnow()
            payment.next_run_at = advance_occurrence(scheduled_for, payment.frequency)
            payment.updated_at = datetime.utcnow()
            db.commit()
            return "completed"
        except TransferError as exc:
            db.rollback()
            reason = exc.payload.get("error") or exc.payload.get("status") or "Transfer rejected"
            return _record_failure(payment_id, scheduled_for, str(reason))
    except Exception:
        db.rollback()
        log.exception("Recurring payment %s crashed; occurrence remains safe to retry", payment_id)
        return "error"
    finally:
        db.close()


def execute_recurring_payments() -> dict:
    summary = {"completed": 0, "retry": 0, "failed": 0, "skipped": 0, "error": 0}
    db = SessionLocal()
    try:
        due_ids = db.execute(
            select(RecurringPayment.id)
            .where(
                RecurringPayment.status == "ACTIVE",
                RecurringPayment.next_run_at <= datetime.utcnow(),
            )
            .order_by(RecurringPayment.next_run_at, RecurringPayment.id)
            .limit(BATCH_SIZE)
        ).scalars().all()
    finally:
        db.close()

    for payment_id in due_ids:
        result = _run_recurring_one(payment_id)
        summary[result] += 1
    if due_ids:
        log.info("Recurring payment scheduler: %s", summary)
    return summary
