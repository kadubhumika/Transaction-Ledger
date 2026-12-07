from datetime import datetime, timezone
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.money import PositiveMoney
from decimal import Decimal


class RecurringPaymentCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    receiver_email: str
    amount: PositiveMoney
    category: str = Field(min_length=1, max_length=80)
    note: Optional[str] = Field(default=None, max_length=255)
    frequency: Literal["DAILY", "WEEKLY", "MONTHLY"]
    first_run_at: datetime
    max_attempts: int = Field(default=3, ge=1, le=10)
    retry_delay_seconds: int = Field(default=60, ge=10, le=86400)

    @field_validator("first_run_at")
    @classmethod
    def require_naive_datetime(cls, value):
        # The existing project stores scheduler timestamps as naive UTC.
        if value.tzinfo is not None:
            return value.astimezone(timezone.utc).replace(tzinfo=None)
        return value


class RecurringPaymentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    receiver_email: str
    amount: Decimal
    category: str
    note: Optional[str]
    frequency: str
    next_run_at: datetime
    status: str
    max_attempts: int
    retry_delay_seconds: int


class RecurringOccurrenceRead(BaseModel):
    id: int
    recurring_payment_id: int
    scheduled_for: datetime
    status: str
    attempt_count: int
    transaction_id: Optional[int]
    next_retry_at: Optional[datetime]
    last_error: Optional[str]
    completed_at: Optional[datetime]
