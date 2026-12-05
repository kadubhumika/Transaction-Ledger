from sqlalchemy import (
    Boolean, CheckConstraint, Column, Integer, Numeric, String,
)

from backend.database import Base


class BankAccount(Base):
    __tablename__ = "bank_accounts"

    __table_args__ = (
        CheckConstraint("balance >= 0", name="ck_balance_non_negative"),
        CheckConstraint("held_balance >= 0", name="ck_held_balance_non_negative"),
        CheckConstraint("held_balance <= balance", name="ck_held_balance_lte_balance"),
        CheckConstraint(
            "account_status IN ('ACTIVE', 'FROZEN', 'CLOSED')",
            name="ck_bank_account_status",
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_email = Column(String, index=True)
    bank_name = Column(String)
    account_no = Column(String, unique=True)
    balance = Column(Numeric(18, 2), default=0)
    # `is_active` continues to mean the user's currently selected account.
    is_active = Column(Boolean, default=False)
    account_status = Column(
        String(10), nullable=False, default="ACTIVE", server_default="ACTIVE"
    )
    held_balance = Column(
        Numeric(18, 2), nullable=False, default=0, server_default="0"
    )

    @property
    def available_balance(self):
        return self.balance - self.held_balance
