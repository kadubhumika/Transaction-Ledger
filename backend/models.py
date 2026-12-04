from sqlalchemy import Column, Integer, String, Boolean, Numeric

from backend.database import Base
from sqlalchemy import DateTime


class User(Base):

    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)

    name = Column(String)

    email = Column(String, unique=True)

    password = Column(String)

    phone_no = Column(String)

    aadhaar_no = Column(String)



    is_verified = Column(Boolean, default=False)

class ScheduledPayment(Base):

    __tablename__ = "scheduled_payments"

    id = Column(Integer, primary_key=True)

    sender_email = Column(String)

    receiver_email = Column(String)

    amount = Column(Numeric(18, 2))

    category = Column(String)

    note = Column(String)

    scheduled_time = Column(DateTime)

    status = Column(String, default="pending")