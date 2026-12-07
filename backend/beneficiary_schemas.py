
import re
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.money import PositiveMoney
from datetime import datetime


class BeneficiaryCreate(BaseModel):
    recipient_email: str = Field(min_length=3, max_length=255)
    nickname: Optional[str] = Field(default=None, max_length=80)

    @field_validator("recipient_email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.strip().lower()

    @field_validator("nickname")
    @classmethod
    def normalize_nickname(cls, value):
        if value is None:
            return None
        value = value.strip()
        return value or None


class BeneficiaryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    recipient_email: str
    nickname: Optional[str] = None
    created_at: datetime


class TransactionPINSetup(BaseModel):
    pin: str = Field(min_length=6, max_length=6)

    @field_validator("pin")
    @classmethod
    def validate_pin(cls, value: str) -> str:
        if not re.fullmatch(r"\d{6}", value):
            raise ValueError("Transaction PIN must contain exactly six digits")
        return value


class TransactionPINChange(BaseModel):
    current_pin: str = Field(min_length=6, max_length=6)
    new_pin: str = Field(min_length=6, max_length=6)

    @field_validator("current_pin", "new_pin")
    @classmethod
    def validate_pin(cls, value: str) -> str:
        if not re.fullmatch(r"\d{6}", value):
            raise ValueError("Transaction PIN must contain exactly six digits")
        return value

    @field_validator("new_pin")
    @classmethod
    def new_pin_must_differ(cls, value: str) -> str:
        return value


class BeneficiaryTransfer(BaseModel):
    amount: PositiveMoney
    category: str = Field(min_length=1, max_length=100)
    note: str = Field(default="", max_length=500)
    pin: str = Field(min_length=6, max_length=6)

    @field_validator("pin")
    @classmethod
    def validate_pin(cls, value: str) -> str:
        if not re.fullmatch(r"\d{6}", value):
            raise ValueError("Transaction PIN must contain exactly six digits")
        return value

    @field_validator("category", "note")
    @classmethod
    def strip_text(cls, value: str) -> str:
        return value.strip()
