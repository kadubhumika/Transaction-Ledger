from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException

from sqlalchemy.orm import Session

from backend.database import get_db

from backend.dependencies import get_current_user, require_self

from backend.models import User

from backend.profile_service import ProfileService

from backend.profile_data import (
    UpdateProfileData,
    AddBalanceData
)

router = APIRouter()

service = ProfileService()

# Demo top-up limit per request. This app is a simulation, so users may add
# "demo money" to their OWN account, but not unlimited amounts, and never to
# anyone else's.
MAX_TOPUP = Decimal("100000")


@router.get("/profile/{email}")
def get_profile(
    email: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):

    require_self(email, user)

    return service.get_profile(
        user.email,
        db
    )


@router.put("/profile/{email}")
def update_profile(
    email: str,
    data: UpdateProfileData,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):

    require_self(email, user)

    return service.update_profile(
        user.email,
        data,
        db
    )


@router.post("/add-balance")
def add_balance(
    data: AddBalanceData,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):

    if data.email:
        require_self(data.email, user)      # 403 if aimed at someone else

    if not (0 < data.amount <= MAX_TOPUP):
        raise HTTPException(
            status_code=400,
            detail=f"Amount must be greater than 0 and at most {MAX_TOPUP:,.2f}"
        )

    return service.add_balance(
        user.email,
        data.amount,
        db
    )
