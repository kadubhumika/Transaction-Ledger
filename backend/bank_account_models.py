from sqlalchemy import Column, Integer, String, Boolean, ForeignKey, CheckConstraint, Numeric
from backend.database import Base

class BankAccount(Base):
    __tablename__ = "bank_accounts"

    # Last line of defence: even a bug elsewhere cannot overdraw an account.
    # (Applied to existing databases by Alembic migration 0002.)
    __table_args__ = (
        CheckConstraint("balance >= 0", name="ck_balance_non_negative"),
    )

    id = Column(Integer, primary_key=True, index=True)

    user_email = Column(String, index=True)

    bank_name = Column(String)   # RBI / SBI / HDFC

    account_no = Column(String, unique=True)

    balance = Column(Numeric(18, 2), default=0)

    is_active = Column(Boolean, default=False)
