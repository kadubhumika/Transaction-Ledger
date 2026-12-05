from fastapi import APIRouter, Depends, Header, HTTPException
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
    idempotency_key: str | None = Header(None, alias="Idempotency-Key", min_length=8, max_length=128),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """A client must reuse the same key when retrying the same transfer."""
    if idempotency_key is None or not idempotency_key.strip():
        raise HTTPException(status_code=428, detail="Idempotency-Key header is required")
    idempotency_key = idempotency_key.strip()

    if data.sender_email:
        require_self(data.sender_email, user)
    data.sender_email = user.email

    if same_email(data.receiver_email, user.email):
        raise HTTPException(status_code=400, detail="Cannot send money to yourself")

    return await service.send_money(data, db, idempotency_key)


@router.get("/history/{email}")
def get_history(
    email: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_self(email, user)
    return service.get_history(user.email, db)
