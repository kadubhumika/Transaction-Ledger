"""Validation and response schemas for transaction history."""
from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from pydantic import field_serializer

from pydantic import BaseModel, ConfigDict, Field, model_validator


class TransactionHistoryFilters(BaseModel):
    page: int = Field(default=1, ge=1)
    limit: int = Field(default=20, ge=1, le=100)
    date_from: date | None = None
    date_to: date | None = None
    min_amount: Decimal | None = Field(default=None, ge=0)
    max_amount: Decimal | None = Field(default=None, ge=0)
    transaction_type: Literal["SENT", "RECEIVED"] | None = None
    status: str | None = Field(default=None, min_length=1, max_length=64)
    search: str | None = Field(default=None, min_length=1, max_length=100)

    @model_validator(mode="after")
    def validate_ranges(self):
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise ValueError("date_from must be on or before date_to")
        if (self.min_amount is not None and self.max_amount is not None
                and self.min_amount > self.max_amount):
            raise ValueError("min_amount must be less than or equal to max_amount")
        return self


class TransactionHistoryItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    sender_email: str | None
    receiver_email: str | None
    sender_account_no: str | None
    receiver_account_no: str | None
    amount: Decimal

    @field_serializer("amount", when_used="json")
    def serialize_amount(self, value: Decimal) -> float:
        return float(value)
    category: str | None
    status: str | None
    note: str | None
    created_at: datetime | None


class TransactionHistoryResponse(BaseModel):
    items: list[TransactionHistoryItem]
    page: int
    limit: int
    total: int
    pages: int
