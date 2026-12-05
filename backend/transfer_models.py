from datetime import datetime

from sqlalchemy import CheckConstraint, Column, DateTime, ForeignKey, Index, Integer, Numeric, String

from backend.database import Base


class TransferHold(Base):

    __tablename__ = "transfer_holds"
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_transfer_hold_amount_positive"),
        CheckConstraint("status IN ('PENDING', 'SETTLED', 'RELEASED')", name="ck_transfer_hold_status"),
        Index("ix_transfer_holds_account_id", "account_id"),
        Index("ix_transfer_holds_transaction_id", "transaction_id"),
    )

    id = Column(Integer, primary_key=True)
    transaction_id = Column(Integer, ForeignKey("transactions.id", ondelete="RESTRICT"), nullable=False)
    account_id = Column(Integer, ForeignKey("bank_accounts.id", ondelete="RESTRICT"), nullable=False)
    amount = Column(Numeric(18, 2), nullable=False)
    status = Column(String(12), nullable=False, default="PENDING", server_default="PENDING")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    settled_at = Column(DateTime, nullable=True)
