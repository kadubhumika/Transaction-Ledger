import logging

from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from backend.bank_account_models import BankAccount
from backend.transaction_models import Transaction
from backend.transfer_core import TransferError, execute_transfer
from backend.websocket_manager import manager
from backend.redis_cache import RedisCache
from backend.redis_client import redis_client

cache = RedisCache()

log = logging.getLogger("ledger.txn")


def invalidate_search_cache():
    try:
        for key in redis_client.scan_iter("search:*"):
            redis_client.delete(key)
    except Exception:
        pass   # the cache is best-effort; the database is the source of truth


class TransactionService:

    async def send_money(self, data, db: Session, idempotency_key: str):

        # The database work is blocking. Run in the threadpool so one transfer
        # waiting on a row lock does not freeze the whole server (WebSockets
        # included). If it ran on the event loop, every transfer would also be
        # serialised behind a single thread.
        try:
            result = await run_in_threadpool(
                execute_transfer,
                db,
                sender_email=data.sender_email,
                receiver_email=data.receiver_email,
                amount=data.amount,
                category=data.category,
                note=data.note,
                idempotency_key=idempotency_key,
            )

        except TransferError as e:

            if e.payload.get("status") == "blocked":
                await self._notify(
                    data.sender_email,
                    f" Transaction BLOCKED due to risk score: {e.payload['risk_score']}"
                )

            return e.payload

        # A replay returns the original transaction without repeating notifications.
        if result.get("idempotency_replayed"):
            return {
                "message": "Transaction already processed",
                "risk_score": result["risk_score"],
                "transaction_id": result["transaction_id"],
                "idempotent_replay": True,
            }

        # ---- after the commit. The money has ALREADY moved, so a failure here
        # (Redis down, closed socket) must never become an error response: the
        # client would retry and pay twice.
        try:
            invalidate_search_cache()

            cache.save_balance(result["sender_email"], result["sender_balance"])
            cache.save_balance(result["receiver_email"], result["receiver_balance"])

            if result["risk_score"] >= 40:
                await manager.send_personal_message(
                    result["sender_email"],
                    f" Warning: risk score {result['risk_score']}"
                )

            await manager.send_personal_message(
                result["sender_email"],
                f"₹{data.amount} sent to {result['receiver_email']}"
            )
            await manager.send_personal_message(
                result["sender_email"],
                f"Balance: {result['sender_balance']}"
            )
            await manager.send_personal_message(
                result["receiver_email"],
                f"₹{data.amount} received from {result['sender_email']}"
            )
            await manager.send_personal_message(
                result["receiver_email"],
                f"Balance: {result['receiver_balance']}"
            )

        except Exception:
            log.exception("post-commit side effects failed for txn %s",
                          result["transaction_id"])

        return {
            "message": "Transaction successful",
            "risk_score": result["risk_score"],
            "transaction_id": result["transaction_id"]
        }

    async def _notify(self, email, message):
        try:
            await manager.send_personal_message(email, message)
        except Exception:
            log.exception("notification failed")

    def get_history(self, email, db: Session):

        active_account = db.query(
            BankAccount
        ).filter(
            BankAccount.user_email == email,
            BankAccount.is_active == True
        ).first()

        if not active_account:
            return []

        history = db.query(
            Transaction
        ).filter(
            (
                    Transaction.sender_account_no ==
                    active_account.account_no
            ) |
            (
                    Transaction.receiver_account_no ==
                    active_account.account_no
            )
        ).all()

        return [
            {
                "sender_email": txn.sender_email,
                "receiver_email": txn.receiver_email,
                "amount": txn.amount,
                "category": txn.category,
                "status": txn.status,
                "note": txn.note,
            }
            for txn in history
        ]