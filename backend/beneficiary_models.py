
from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.sql import func

from backend.database import Base


class Beneficiary(Base):
    __tablename__ = "beneficiaries"

    __table_args__ = (
        UniqueConstraint(
            "owner_email",
            "recipient_email",
            name="uq_beneficiary_owner_recipient",
        ),
    )

    id = Column(Integer, primary_key=True, index=True)

    owner_email = Column(
        String,
        ForeignKey("users.email", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    recipient_email = Column(
        String,
        ForeignKey("users.email", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    nickname = Column(String(80), nullable=True)

    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class TransactionPIN(Base):
    __tablename__ = "transaction_pins"

    __table_args__ = (
        CheckConstraint(
            "failed_attempts >= 0",
            name="ck_transaction_pin_failed_attempts",
        ),
    )

    id = Column(Integer, primary_key=True, index=True)

    user_email = Column(
        String,
        ForeignKey("users.email", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )

    pin_hash = Column(String(255), nullable=False)

    failed_attempts = Column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
    )

    locked_until = Column(DateTime(timezone=True), nullable=True)

    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
