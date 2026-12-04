
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.bank_account_models import BankAccount
from backend.fraud_service import FraudService
from backend.money import CENT
from backend.transaction_models import Transaction

TXN_SUCCESS = "Sucessfull Transaction"   # (sic) existing rows and analytics use this exact text

fraud = FraudService()


class TransferError(Exception):
    """A business-rule failure (not a crash). `payload` is the JSON we return."""

    def __init__(self, payload: dict):
        super().__init__(payload.get("error") or payload.get("status"))
        self.payload = payload


def _active_account(db: Session, email: str):
    return db.execute(
        select(BankAccount).where(
            BankAccount.user_email == email,
            BankAccount.is_active == True      # noqa: E712
        )
    ).scalars().first()


def lock_accounts_in_order(db: Session, account_ids):

    locked = {}
    for account_id in sorted(set(account_ids)):
        locked[account_id] = db.execute(
            select(BankAccount)
            .where(BankAccount.id == account_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).scalar_one()
    return locked


def transfer_in_txn(db: Session, *, sender_email, receiver_email, amount,
                    category, note, check_fraud=True) -> dict:
    """Run a transfer inside the caller's transaction. Does NOT commit.
    Raises TransferError on business failures (caller rolls back)."""

    # Defence in depth: the API already validates, but the scheduler and any
    # future caller reach this function too.
    if isinstance(amount, float):
        raise TypeError("amount must be a Decimal (or int), never a float")

    if amount is None:
        raise TransferError({"error": "Amount must be positive"})

    amount = Decimal(amount)

    if not amount.is_finite():
        raise TransferError({"error": "Invalid amount"})

    if amount != amount.quantize(CENT):
        raise TransferError({"error": "Amount can have at most 2 decimal places"})

    if amount <= 0:
        raise TransferError({"error": "Amount must be positive"})

    sender = _active_account(db, sender_email)
    receiver = _active_account(db, receiver_email)

    if not sender:
        raise TransferError({"error": "sender account not found"})

    if not receiver:
        raise TransferError({"error": "receiver account not found"})

    if sender.id == receiver.id:
        raise TransferError({"error": "Cannot transfer to the same account"})

    # Cheap early exit on an UNLOCKED read (same behaviour as before: a request
    # that cannot possibly succeed does not touch the fraud counters).
    # The authoritative check is the one after the locks below.
    if sender.balance < amount:
        raise TransferError({"error": "Insufficient balance"})

    # Fraud scoring talks to Redis, so it runs BEFORE we take database locks
    # (never hold row locks across a network call).
    risk_score = fraud.calculate_risk(sender, receiver, amount) if check_fraud else 0

    if risk_score >= 70:
        raise TransferError({"status": "blocked", "risk_score": risk_score})

    locked = lock_accounts_in_order(db, [sender.id, receiver.id])
    sender, receiver = locked[sender.id], locked[receiver.id]

    if sender.balance < amount:            # checked WHILE holding the lock
        raise TransferError({"error": "Insufficient balance"})

    sender.balance -= amount
    receiver.balance += amount

    txn = Transaction(
        sender_email=sender_email,
        receiver_email=receiver_email,
        sender_account_no=sender.account_no,
        receiver_account_no=receiver.account_no,
        amount=amount,
        category=category,
        status=TXN_SUCCESS,
        note=note,
    )
    db.add(txn)
    db.flush()                             # assigns txn.id

    # Read everything we need NOW: after commit SQLAlchemy expires the objects.
    return {
        "transaction_id": txn.id,
        "risk_score": risk_score,
        "sender_email": sender.user_email,
        "receiver_email": receiver.user_email,
        "sender_balance": sender.balance,
        "receiver_balance": receiver.balance,
    }


def execute_transfer(db: Session, **kwargs) -> dict:
    """A transfer in its own transaction: commit on success, roll back on ANY failure."""
    try:
        result = transfer_in_txn(db, **kwargs)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise
