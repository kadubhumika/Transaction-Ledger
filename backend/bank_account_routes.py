from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.bank_account_models import BankAccount
from backend.core import validate_accountNo
from backend.database import get_db
from backend.dependencies import get_current_user, require_self
from backend.models import User
from backend.redis_client import redis_client

router = APIRouter()


class CreateAccountData(BaseModel):
    bank_name: str
    account_no: str
    # Accepted (the old frontend sends it) but IGNORED. Letting the caller pick
    # an opening balance meant anyone could create money. Use /add-balance.
    balance: Optional[Decimal] = None


class SwitchAccountData(BaseModel):
    account_no: str


@router.post("/accounts/create")
def create_account(
    data: CreateAccountData,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    if not data.bank_name.strip():
        raise HTTPException(status_code=400, detail="Bank name is required")

    if not validate_accountNo(data.account_no):
        raise HTTPException(
            status_code=400,
            detail="Account number must be at least 10 digits"
        )

    existing = db.query(BankAccount).filter(
        BankAccount.user_email == user.email      # owner = the token, not the body
    ).first()

    account = BankAccount(
        user_email=user.email,
        bank_name=data.bank_name.strip(),
        account_no=data.account_no,
        balance=0,
        is_active=False if existing else True
    )

    try:
        db.add(account)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=400, detail="Account number already exists")

    return {"message": "Account created"}


@router.get("/accounts/{email}")
def get_accounts(
    email: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    require_self(email, user)

    accounts = db.query(BankAccount).filter(
        BankAccount.user_email == user.email
    ).all()
    return accounts


@router.post("/accounts/switch")
def switch_account(
    data: SwitchAccountData,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    # Find the target FIRST. (The old code deactivated every account before
    # checking it existed.) It must belong to the caller.
    account = db.query(BankAccount).filter(
        BankAccount.account_no == data.account_no,
        BankAccount.user_email == user.email
    ).first()

    if not account:
        return {"error": "Account not found"}

    db.query(BankAccount).filter(
        BankAccount.user_email == user.email
    ).update({"is_active": False})

    account.is_active = True
    db.commit()

    redis_client.delete(f"profile:{user.email}")
    redis_client.delete(f"analytics:{user.email}")

    return {"message": "Active account switched"}


@router.get("/accounts/active/{email}")
def active_account(
    email: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    require_self(email, user)

    account = db.query(BankAccount).filter(
        BankAccount.user_email == user.email,
        BankAccount.is_active == True
    ).first()
    return account


@router.get("/accounts/summary/{email}")
def summary(
    email: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    require_self(email, user)

    total = db.query(
        func.sum(BankAccount.balance)
    ).filter(
        BankAccount.user_email == user.email
    ).scalar()
    return {"total_balance": total or 0}
