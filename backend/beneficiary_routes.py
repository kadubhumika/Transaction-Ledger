
from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.orm import Session
from backend.beneficiary_models import Beneficiary

from backend.database import get_db
from backend.dependencies import get_current_user
from backend.models import User
from backend.beneficiary_schemas import (
    BeneficiaryCreate,
    BeneficiaryRead,
    BeneficiaryTransfer,
    TransactionPINChange,
    TransactionPINSetup,
)
from backend.beneficiary_service import BeneficiaryService
from backend.transaction_data import SendMoneyData
from backend.transaction_service import TransactionService


router = APIRouter(tags=["Beneficiaries"])

beneficiary_service = BeneficiaryService()
transaction_service = TransactionService()


@router.post("/beneficiaries", response_model=BeneficiaryRead, status_code=201)
def create_beneficiary(
    data: BeneficiaryCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return beneficiary_service.create_beneficiary(
        db,
        user.email,
        data.recipient_email,
        data.nickname,
    )


@router.get("/beneficiaries", response_model=list[BeneficiaryRead])
def list_beneficiaries(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return beneficiary_service.list_beneficiaries(db, user.email)


@router.delete("/beneficiaries/{beneficiary_id}")
def delete_beneficiary(
    beneficiary_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return beneficiary_service.delete_beneficiary(
        db,
        user.email,
        beneficiary_id,
    )


@router.post("/security/transaction-pin")
def setup_transaction_pin(
    data: TransactionPINSetup,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return beneficiary_service.setup_pin(db, user.email, data.pin)


@router.put("/security/transaction-pin")
def change_transaction_pin(
    data: TransactionPINChange,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return beneficiary_service.change_pin(
        db,
        user.email,
        data.current_pin,
        data.new_pin,
    )


@router.post("/beneficiaries/{beneficiary_id}/transfer")
async def transfer_to_beneficiary(
    beneficiary_id: int,
    data: BeneficiaryTransfer,
    idempotency_key: str | None = Header(
        None,
        alias="Idempotency-Key",
        min_length=8,
        max_length=128,
    ),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not idempotency_key or not idempotency_key.strip():
        raise HTTPException(
            status_code=428,
            detail="Idempotency-Key header is required",
        )

    beneficiary = db.query(Beneficiary).filter(
        Beneficiary.id == beneficiary_id,
        Beneficiary.owner_email == user.email,
    ).first()

    if not beneficiary:
        raise HTTPException(404, "Beneficiary not found")

    beneficiary_service.verify_pin(db, user.email, data.pin)

    transfer_data = SendMoneyData(
        sender_email=user.email,
        receiver_email=beneficiary.recipient_email,
        amount=data.amount,
        category=data.category,
        note=data.note,
    )

    return await transaction_service.send_money(
        transfer_data,
        db,
        idempotency_key.strip(),
    )
