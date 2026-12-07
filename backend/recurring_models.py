from datetime import datetime

from sqlalchemy import (
    CheckConstraint, Column, DateTime, ForeignKey, Index, Integer, Numeric,
    String, Text, UniqueConstraint,
)

from backend.database import Base


class RecurringPayment(Base):
    __tablename__ = "recurring_payments"
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_recurring_amount_positive"),
        CheckConstraint(
            "frequency IN ('DAILY', 'WEEKLY', 'MONTHLY')",
            name="ck_recurring_frequency",
        ),
        CheckConstraint(
            "status IN ('ACTIVE', 'PAUSED', 'CANCELLED')",
            name="ck_recurring_status",
        ),
        CheckConstraint("max_attempts > 0", name="ck_recurring_max_attempts"),
        CheckConstraint(
            "retry_delay_seconds > 0", name="ck_recurring_retry_delay_positive"
        ),
        Index("ix_recurring_due", "status", "next_run_at"),
    )

    id = Column(Integer, primary_key=True)
    sender_email = Column(String, nullable=False, index=True)
    receiver_email = Column(String, nullable=False)
    amount = Column(Numeric(18, 2), nullable=False)
    category = Column(String, nullable=False)
    note = Column(String, nullable=True)
    frequency = Column(String(10), nullable=False)
    next_run_at = Column(DateTime, nullable=False)
    status = Column(String(12), nullable=False, default="ACTIVE", server_default="ACTIVE")
    max_attempts = Column(Integer, nullable=False, default=3, server_default="3")
    retry_delay_seconds = Column(Integer, nullable=False, default=60, server_default="60")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)


class RecurringPaymentOccurrence(Base):
    __tablename__ = "recurring_payment_occurrences"
    __table_args__ = (
        UniqueConstraint(
            "recurring_payment_id", "scheduled_for",
            name="uq_recurring_occurrence_date",
        ),
        UniqueConstraint("idempotency_key", name="uq_recurring_occurrence_idempotency"),
        CheckConstraint(
            "status IN ('RETRY', 'SUCCEEDED', 'FAILED')",
            name="ck_recurring_occurrence_status",
        ),
        Index("ix_recurring_occurrence_retry", "status", "next_retry_at"),
    )

    id = Column(Integer, primary_key=True)
    recurring_payment_id = Column(
        Integer, ForeignKey("recurring_payments.id", ondelete="RESTRICT"), nullable=False
    )
    scheduled_for = Column(DateTime, nullable=False)
    idempotency_key = Column(String(128), nullable=False)
    status = Column(String(12), nullable=False, default="RETRY", server_default="RETRY")
    attempt_count = Column(Integer, nullable=False, default=0, server_default="0")
    transaction_id = Column(
        Integer, ForeignKey("transactions.id", ondelete="RESTRICT"), nullable=True
    )
    next_retry_at = Column(DateTime, nullable=True)
    last_error = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    completed_at = Column(DateTime, nullable=True)
