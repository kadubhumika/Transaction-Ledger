
import hashlib
import json
from datetime import datetime, time
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.bank_account_models import BankAccount
from backend.config import settings
from backend.fraud_service import FraudService
from backend.money import CENT
from backend.transaction_models import Transaction
from backend.transfer_models import TransferHold
from backend.ledger_service import post_transfer

TransactionModel = Transaction

TXN_SUCCESS = "Sucessfull Transaction"  # Existing persisted spelling; do not change.
fraud = FraudService()


class TransferError(Exception):
    """A business-rule failure. `payload` is safe to return to the API caller."""

    def __init__(self, payload: dict):
        super().__init__(payload.get("error") or payload.get("status"))
        self.payload = payload


def _active_account(db: Session, email: str):
    # `is_active` means selected account, not lifecycle state.
    return db.execute(
        select(BankAccount).where(
            BankAccount.user_email == email,
            BankAccount.is_active.is_(True),
        )
    ).scalars().first()


def lock_accounts_in_order(db: Session, account_ids):
    """Lock all account rows in ascending primary-key order to avoid deadlocks."""
    locked = {}
    for account_id in sorted(set(account_ids)):
        locked[account_id] = db.execute(
            select(BankAccount)
            .where(BankAccount.id == account_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).scalar_one()
    return locked


def _request_hash(*, sender_email, receiver_email, amount, category, note) -> str:
    canonical = {
        "sender_email": sender_email.strip().lower(),
        "receiver_email": receiver_email.strip().lower(),
        "amount": format(Decimal(amount).quantize(CENT), ".2f"),
        "category": category or "",
        "note": note or "",
    }
    raw = json.dumps(canonical, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _replay_existing(db: Session, *, sender_email, idempotency_key, digest):
    existing = db.execute(
        select(Transaction).where(
            Transaction.sender_email == sender_email,
            Transaction.idempotency_key == idempotency_key,
        )
    ).scalar_one_or_none()
    if existing is None:
        return None
    if existing.request_hash != digest:
        raise TransferError({
            "error": "Idempotency key was already used for a different transfer",
            "status_code": 409,
        })
    sender = db.execute(
        select(BankAccount).where(BankAccount.account_no == existing.sender_account_no)
    ).scalar_one_or_none()
    receiver = db.execute(
        select(BankAccount).where(BankAccount.account_no == existing.receiver_account_no)
    ).scalar_one_or_none()
    return {
        "transaction_id": existing.id,
        "risk_score": existing.risk_score or 0,
        "sender_email": existing.sender_email,
        "receiver_email": existing.receiver_email,
        "sender_balance": sender.balance if sender else None,
        "receiver_balance": receiver.balance if receiver else None,
        "idempotency_replayed": True,
    }


def transfer_in_txn(
    db: Session, *, sender_email, receiver_email, amount, category, note,
    check_fraud=True, idempotency_key=None,
) -> dict:
    """Run transfer in caller's DB transaction. Never commits here."""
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

    digest = _request_hash(
        sender_email=sender_email, receiver_email=receiver_email,
        amount=amount, category=category, note=note,
    )
    if idempotency_key:
        replay = _replay_existing(
            db, sender_email=sender_email, idempotency_key=idempotency_key, digest=digest
        )
        if replay is not None:
            return replay

    sender = _active_account(db, sender_email)
    receiver = _active_account(db, receiver_email)
    if not sender:
        raise TransferError({"error": "sender account not found"})
    if not receiver:
        raise TransferError({"error": "receiver account not found"})
    if sender.id == receiver.id:
        raise TransferError({"error": "Cannot transfer to the same account"})

    # Cheap pre-check: reject obviously impossible transfers before calling Redis.
    # This is only an early check; the authoritative check happens after row locking.
    preliminary_available = sender.balance - sender.held_balance

    if preliminary_available < amount:
        raise TransferError({"error": "Insufficient balance"})

    # Fraud service can call Redis. Never hold database row locks during network I/O.
    risk_score = fraud.calculate_risk(sender, receiver, amount) if check_fraud else 0
    if risk_score >= 70:
        raise TransferError({"status": "blocked", "risk_score": risk_score})

    locked = lock_accounts_in_order(db, [sender.id, receiver.id])
    sender, receiver = locked[sender.id], locked[receiver.id]

    if sender.account_status != "ACTIVE":
        raise TransferError({"error": f"Sender account is {sender.account_status.lower()}"})
    if receiver.account_status != "ACTIVE":
        raise TransferError({"error": f"Receiver account is {receiver.account_status.lower()}"})

    available = sender.balance - sender.held_balance
    if available < amount:
        raise TransferError({"error": "Insufficient balance"})

    # Sender row lock serializes outgoing transfers for this account. Sum only
    # successful transfers in the current UTC calendar day.
    now = datetime.utcnow()
    day_start = datetime.combine(now.date(), time.min)
    sent_today = db.execute(
        select(func.coalesce(func.sum(TransactionModel.amount), 0)).where(
            TransactionModel.sender_account_no == sender.account_no,
            TransactionModel.status == TXN_SUCCESS,
            TransactionModel.created_at >= day_start,
        )
    ).scalar_one()
    if Decimal(sent_today) + amount > settings.DAILY_TRANSFER_LIMIT:
        raise TransferError({
            "error": "Daily transfer limit exceeded",
            "daily_limit": str(settings.DAILY_TRANSFER_LIMIT),
            "sent_today": str(Decimal(sent_today)),
        })

    # Reserve first, then settle, all within this same atomic DB transaction.
    # The hold is auditable; it does not remain pending after a successful
    # synchronous transfer. A crash rolls back the hold and both balance changes.
    sender.held_balance += amount
    db.flush()

    sender.balance -= amount
    receiver.balance += amount
    sender.held_balance -= amount

    txn = Transaction(
        sender_email=sender_email,
        receiver_email=receiver_email,
        sender_account_no=sender.account_no,
        receiver_account_no=receiver.account_no,
        amount=amount,
        category=category,
        status=TXN_SUCCESS,
        note=note,
        idempotency_key=idempotency_key,
        request_hash=digest if idempotency_key else None,
        risk_score=risk_score,
    )
    db.add(txn)
    db.flush()

    # Post matching debit/credit entries in this same transaction.
    post_transfer(db, transaction=txn, sender=sender, receiver=receiver)

    hold = TransferHold(
        transaction_id=txn.id,
        account_id=sender.id,
        amount=amount,
        status="PENDING",
    )
    db.add(hold)
    db.flush()
    hold.status = "SETTLED"
    hold.settled_at = datetime.utcnow()

    return {
        "transaction_id": txn.id,
        "risk_score": risk_score,
        "sender_email": sender.user_email,
        "receiver_email": receiver.user_email,
        "sender_balance": sender.balance,
        "receiver_balance": receiver.balance,
        "idempotency_replayed": False,
    }


def execute_transfer(db: Session, **kwargs) -> dict:
    """Own a transaction; recover safely from concurrent duplicate-key races."""
    try:
        result = transfer_in_txn(db, **kwargs)
        db.commit()
        return result
    except IntegrityError:
        db.rollback()
        key = kwargs.get("idempotency_key")
        sender = kwargs.get("sender_email")
        if key and sender:
            digest = _request_hash(
                sender_email=sender,
                receiver_email=kwargs.get("receiver_email"),
                amount=kwargs.get("amount"),
                category=kwargs.get("category"),
                note=kwargs.get("note"),
            )
            replay = _replay_existing(
                db, sender_email=sender, idempotency_key=key, digest=digest
            )
            if replay is not None:
                return replay
        raise
    except Exception:
        db.rollback()
        raise
