from typing import Optional

from pydantic import BaseModel

from backend.money import Money


class UpdateProfileData(BaseModel):

    name: str

    phone_no: str

    bank_name: str


class AddBalanceData(BaseModel):

    # Ignored: the account credited is always the logged-in user's.
    email: Optional[str] = None

    # Money (not PositiveMoney): zero / negative / too-large amounts are rejected by
    # the route with a clear 400 message (see MAX_TOPUP in profile_routes.py).
    amount: Money
