from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.dependencies import get_current_user
from backend.models import User
from backend.recurring_schemas import (
    RecurringOccurrenceRead, RecurringPaymentCreate, RecurringPaymentRead,
)
from backend.recurring_service import (
    change_status, create_recurring_payment, list_occurrences,
)

router = APIRouter(prefix="/recurring-payments", tags=["Recurring payments"])


@router.post("", response_model=RecurringPaymentRead, status_code=201)
def create_recurring(
    data: RecurringPaymentCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return create_recurring_payment(db, user=user, data=data)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("", response_model=list[RecurringPaymentRead])
def get_recurring_payments(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from sqlalchemy import select
    from backend.recurring_models import RecurringPayment

    return db.execute(
        select(RecurringPayment)
        .where(RecurringPayment.sender_email == user.email)
        .order_by(RecurringPayment.created_at.desc())
    ).scalars().all()


@router.post("/{payment_id}/pause", response_model=RecurringPaymentRead)
def pause_recurring(
    payment_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return _change(db, payment_id, user, "pause")


@router.post("/{payment_id}/resume", response_model=RecurringPaymentRead)
def resume_recurring(
    payment_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return _change(db, payment_id, user, "resume")


@router.post("/{payment_id}/cancel", response_model=RecurringPaymentRead)
def cancel_recurring(
    payment_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return _change(db, payment_id, user, "cancel")


@router.get("/{payment_id}/occurrences", response_model=list[RecurringOccurrenceRead])
def get_occurrences(
    payment_id: int,
    limit: int = Query(default=50, ge=1, le=200),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rows = list_occurrences(db, payment_id=payment_id, user=user, limit=limit)
    return [
        {
            "id": row.id,
            "recurring_payment_id": row.recurring_payment_id,
            "scheduled_for": row.scheduled_for,
            "status": row.status,
            "attempt_count": row.attempt_count,
            "transaction_id": row.transaction_id,
            "next_retry_at": row.next_retry_at,
            "last_error": row.last_error,
            "completed_at": row.completed_at,
        }
        for row in rows
    ]


def _change(db, payment_id, user, action):
    try:
        return change_status(db, payment_id=payment_id, user=user, action=action)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
