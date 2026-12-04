from fastapi import APIRouter, Depends, HTTPException

from sqlalchemy.orm import Session

from backend.database import get_db

from backend.dependencies import get_current_user, require_self, same_email

from backend.models import User

from backend.transaction_data import SendMoneyData

from backend.transaction_service import TransactionService

router = APIRouter()

service = TransactionService()


@router.post("/send-money")
async def send_money(
    data: SendMoneyData,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):

    # Identity comes from the token, never from the request body.
    if data.sender_email:
        require_self(data.sender_email, user)   # 403 if someone tries to spoof it

    data.sender_email = user.email

    if same_email(data.receiver_email, user.email):
        raise HTTPException(status_code=400, detail="Cannot send money to yourself")

    return await service.send_money(data, db)


@router.get("/history/{email}")
def get_history(
    email: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):

    require_self(email, user)

    return service.get_history(
        user.email,
        db
    )
