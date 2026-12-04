from decimal import Decimal

from sqlalchemy.orm import Session
from sqlalchemy import func
from backend.database import SessionLocal
from backend.transaction_models import Transaction
from datetime import datetime
from backend.bank_account_models import BankAccount

def get_user_analytics(email: str):

    # Closed in `finally`: the early "no active account" return used to leak
    # the session.
    db: Session = SessionLocal()

    try:
        return _compute_analytics(email, db)

    finally:
        db.close()


def _compute_analytics(email: str, db: Session):

    active_account = db.query(
        BankAccount
    ).filter(
        BankAccount.user_email == email,
        BankAccount.is_active == True
    ).first()

    if not active_account:
        return {
            "total_sent": Decimal("0.00"),
            "total_received": Decimal("0.00"),
            "top_category": "None",
            "monthly_spending": Decimal("0.00")
        }
    total_sent = db.query(
        func.sum(Transaction.amount)
    ).filter(
        Transaction.sender_account_no ==
        active_account.account_no,

        Transaction.status ==
        "Sucessfull Transaction"
    ).scalar()

    total_received = db.query(
        func.sum(Transaction.amount)
    ).filter(
        Transaction.receiver_account_no ==
        active_account.account_no,

        Transaction.status ==
        "Sucessfull Transaction"
    ).scalar()

    top_category_data = db.query(
        Transaction.category,
        func.sum(Transaction.amount)
    ).filter(
        Transaction.sender_account_no ==
        active_account.account_no,

        Transaction.status ==
        "Sucessfull Transaction"
    ).group_by(
        Transaction.category
    ).order_by(
        func.sum(Transaction.amount).desc()
    ).first()
    # created_at is stored in UTC, so compare with UTC (not the server's local clock)
    current_month = datetime.utcnow().month
    current_year = datetime.utcnow().year
    monthly_spending = db.query(
        func.sum(Transaction.amount)
    ).filter(
        Transaction.sender_account_no ==
        active_account.account_no,

        Transaction.status ==
        "Sucessfull Transaction",

        func.extract(
            "month",
            Transaction.created_at
        ) == current_month,

        func.extract(
            "year",
            Transaction.created_at
        ) == current_year
    ).scalar()

    # SUM() of NUMERIC(18,2) is an exact Decimal (None when there are no rows).
    return {
        "total_sent": total_sent or Decimal("0.00"),
        "total_received": total_received or Decimal("0.00"),
        "top_category": top_category_data[0] if top_category_data else "None",
        "monthly_spending": monthly_spending or Decimal("0.00")
    }
