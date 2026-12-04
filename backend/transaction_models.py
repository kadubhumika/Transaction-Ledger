from datetime import datetime

from sqlalchemy import Column, Integer, String, ForeignKey, DateTime, Numeric
from backend.database import Base

class Transaction(Base):
    __tablename__ = "transactions"

    id = Column(Integer, primary_key=True)

    sender_email = Column(String)
    receiver_email = Column(String)

    sender_account_no = Column(String)
    receiver_account_no = Column(String)

    amount = Column(Numeric(18, 2))

    category = Column(String)
    status = Column(String)
    note = Column(String)

    created_at = Column(
        DateTime,
        default=datetime.utcnow
    )