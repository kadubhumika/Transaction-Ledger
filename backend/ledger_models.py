"""Double-entry journal models. Posted rows are immutable."""
from datetime import datetime
from sqlalchemy import (CheckConstraint, Column, DateTime, ForeignKey, Integer,
                        Numeric, String, UniqueConstraint, Index, event)
from sqlalchemy.orm import Session
from backend.database import Base

class LedgerAccount(Base):
    __tablename__ = "ledger_accounts"
    __table_args__ = (UniqueConstraint("bank_account_id", name="uq_ledger_bank_account"),)
    id = Column(Integer, primary_key=True)
    code = Column(String(64), nullable=False, unique=True)
    name = Column(String(120), nullable=False)
    account_type = Column(String(20), nullable=False)  # CUSTOMER / EQUITY / CLEARING
    bank_account_id = Column(Integer, ForeignKey("bank_accounts.id", ondelete="RESTRICT"), nullable=True)

class JournalEntry(Base):
    __tablename__ = "journal_entries"
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_journal_amount_positive"),
        CheckConstraint("direction IN ('DEBIT', 'CREDIT')", name="ck_journal_direction"),
        Index("ix_journal_account_posted", "ledger_account_id", "id"),
    )
    id = Column(Integer, primary_key=True)
    journal_id = Column(Integer, ForeignKey("journal_batches.id", ondelete="RESTRICT"), nullable=False)
    ledger_account_id = Column(Integer, ForeignKey("ledger_accounts.id", ondelete="RESTRICT"), nullable=False)
    direction = Column(String(6), nullable=False)
    amount = Column(Numeric(18, 2), nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

class JournalBatch(Base):
    __tablename__ = "journal_batches"
    __table_args__ = (UniqueConstraint("source_type", "source_id", name="uq_journal_source"),)
    id = Column(Integer, primary_key=True)
    source_type = Column(String(32), nullable=False)
    source_id = Column(String(128), nullable=False)
    description = Column(String(255), nullable=False)
    reversal_of_id = Column(Integer, ForeignKey("journal_batches.id", ondelete="RESTRICT"), nullable=True, unique=True)
    posted_at = Column(DateTime, nullable=False, default=datetime.utcnow)

@event.listens_for(Session, "before_flush")
def _prevent_posted_entry_mutation(session, flush_context, instances):
    for obj in session.dirty:
        if isinstance(obj, (JournalEntry, JournalBatch)) and session.is_modified(obj, include_collections=False):
            raise ValueError("Posted ledger records are append-only; create a reversal instead")
    for obj in session.deleted:
        if isinstance(obj, (JournalEntry, JournalBatch)):
            raise ValueError("Posted ledger records cannot be deleted")
