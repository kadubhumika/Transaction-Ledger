from fastapi import APIRouter, Depends, HTTPException

from backend.data_class import ScheduledPaymentCreate

from backend.dependencies import get_current_user, require_self, same_email

from backend.models import User

from backend.scheduled_service import create_scheduled_payment

router = APIRouter()


@router.post("/schedule-payment")
def schedule_payment(
    data: ScheduledPaymentCreate,
    user: User = Depends(get_current_user)
):

    if data.sender_email:
        require_self(data.sender_email, user)   # no scheduling payments from other people

    data.sender_email = user.email

    if same_email(data.receiver_email, user.email):
        raise HTTPException(status_code=400, detail="Cannot send money to yourself")

    return create_scheduled_payment(data)
