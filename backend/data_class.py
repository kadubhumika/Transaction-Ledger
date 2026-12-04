from datetime import datetime
from typing import Optional

from pydantic import BaseModel, EmailStr, Field, ConfigDict

from backend.money import PositiveMoney


class SignupData(BaseModel):
    name: str
    email: EmailStr
    password: str
    phone_no: str
    bank_name: str
    aadhaar_no: str
    account_no: str


class LoginData(BaseModel):
    email: EmailStr
    password: str


class OTPVerifyData(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    email: EmailStr
    otp: str = Field(
        min_length=6,
        max_length=6,
        pattern=r"^[0-9]{6}$",
        description="A six-digit numeric one-time password.",
    )


class ScheduledPaymentCreate(BaseModel):
    # Ignored for identity: always the logged-in user (from the token).
    sender_email: Optional[str] = None
    receiver_email: str
    amount: PositiveMoney
    category: str
    note: str
    scheduled_date: str
    scheduled_time: str
