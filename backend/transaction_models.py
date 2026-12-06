from datetime import datetime

from sqlalchemy import (
    Column, DateTime, ForeignKeyConstraint, Integer, Numeric, String,
    UniqueConstraint, Index,
)

from backend.database import Base


class Transaction(Base):
    __tablename__ = "transactions"
    __table_args__ = (
        UniqueConstraint(
            "sender_email", "idempotency_key", name="uq_transaction_sender_idempotency"
        ),
        Index("ix_transactions_sender_history", "sender_account_no", "created_at", "id"),
        Index("ix_transactions_receiver_history", "receiver_account_no", "created_at", "id"),
    )

    id = Column(Integer, primary_key=True)
    sender_email = Column(String)
    receiver_email = Column(String)
    sender_account_no = Column(String)
    receiver_account_no = Column(String)
    amount = Column(Numeric(18, 2))
    category = Column(String)
    status = Column(String)
    note = Column(String)
    created_at = Column(DateTime, default=datetime.utcnow)

    # Nullable for legacy/internal transactions. API transfers always provide it.
    idempotency_key = Column(String(128), nullable=True)
    request_hash = Column(String(64), nullable=True)
    risk_score = Column(Integer, nullable=False, default=0, server_default="0")
