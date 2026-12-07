from calendar import monthrange
from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.dependencies import same_email
from backend.models import User
from backend.recurring_models import RecurringPayment, RecurringPaymentOccurrence


def advance_occurrence(value: datetime, frequency: str) -> datetime:
    """Advance from the scheduled date, not execution time (prevents schedule drift)."""
    if frequency == "DAILY":
        return value + timedelta(days=1)
    if frequency == "WEEKLY":
        return value + timedelta(weeks=1)
    if frequency == "MONTHLY":
        year = value.year + (1 if value.month == 12 else 0)
        month = 1 if value.month == 12 else value.month + 1
        day = min(value.day, monthrange(year, month)[1])
        return value.replace(year=year, month=month, day=day)
    raise ValueError("Unsupported recurrence frequency")


def create_recurring_payment(db: Session, *, user: User, data) -> RecurringPayment:
    if same_email(user.email, data.receiver_email):
        raise ValueError("Cannot create a recurring payment to yourself")
    receiver = db.execute(
        select(User).where(User.email == data.receiver_email)
    ).scalar_one_or_none()
    if receiver is None:
        raise ValueError("Receiver user not found")

    payment = RecurringPayment(
        sender_email=user.email,
        receiver_email=data.receiver_email,
        amount=Decimal(data.amount),
        category=data.category,
        note=data.note,
        frequency=data.frequency,
        next_run_at=data.first_run_at,
        status="ACTIVE",
        max_attempts=data.max_attempts,
        retry_delay_seconds=data.retry_delay_seconds,
    )
    db.add(payment)
    db.commit()
    db.refresh(payment)
    return payment


def get_owned_payment(db: Session, payment_id: int, user: User) -> RecurringPayment:
    payment = db.execute(
        select(RecurringPayment).where(
            RecurringPayment.id == payment_id,
            RecurringPayment.sender_email == user.email,
        )
    ).scalar_one_or_none()
    if payment is None:
        raise LookupError("Recurring payment not found")
    return payment


def change_status(db: Session, *, payment_id: int, user: User, action: str):
    payment = get_owned_payment(db, payment_id, user)
    if payment.status == "CANCELLED":
        raise ValueError("Cancelled recurring payments cannot be changed")
    if action == "pause":
        if payment.status != "ACTIVE":
            raise ValueError("Only active recurring payments can be paused")
        payment.status = "PAUSED"
    elif action == "resume":
        if payment.status != "PAUSED":
            raise ValueError("Only paused recurring payments can be resumed")
        payment.status = "ACTIVE"
    elif action == "cancel":
        payment.status = "CANCELLED"
    else:
        raise ValueError("Unsupported action")
    payment.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(payment)
    return payment


def list_occurrences(db: Session, *, payment_id: int, user: User, limit: int = 50):
    get_owned_payment(db, payment_id, user)
    rows = db.execute(
        select(RecurringPaymentOccurrence)
        .where(RecurringPaymentOccurrence.recurring_payment_id == payment_id)
        .order_by(RecurringPaymentOccurrence.scheduled_for.desc())
        .limit(limit)
    ).scalars().all()
    return rows
