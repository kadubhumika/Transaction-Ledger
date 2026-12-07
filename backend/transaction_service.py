import logging
from datetime import datetime, time, timedelta

from sqlalchemy import or_

from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from backend.bank_account_models import BankAccount
from backend.transaction_models import Transaction
from backend.transaction_history_schemas import TransactionHistoryFilters
from backend.transfer_core import TransferError, execute_transfer

from backend.redis_cache import RedisCache
import json

from backend.redis_client import redis_client
from backend.websocket_pubsub import publish_notification
from backend.websocket_pubsub import publish_notification

cache = RedisCache()

log = logging.getLogger("ledger.txn")


def invalidate_search_cache():
    try:
        for key in redis_client.scan_iter("search:*"):
            redis_client.delete(key)
    except Exception:
        pass   # the cache is best-effort; the database is the source of truth


class TransactionService:

    async def _publish_notification(self, email: str, message: str):
        await run_in_threadpool(
            publish_notification,
            email,
            message,
        )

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
                await self._publish_notification(
                    result["sender_email"],
                    f"Warning: risk score {result['risk_score']}"
                )

            await self._publish_notification(
                result["sender_email"],
                f"₹{data.amount} sent to {result['receiver_email']}"
            )

            await self._publish_notification(
                result["sender_email"],
                f"Balance: {result['sender_balance']}"
            )

            await self._publish_notification(
                result["receiver_email"],
                f"₹{data.amount} received from {result['sender_email']}"
            )

            await self._publish_notification(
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
            await self._publish_notification(email, message)
        except Exception:
            log.exception("notification publishing failed for %s", email)

    def _build_history_query(self, email: str, db: Session, filters: TransactionHistoryFilters):
        """Build one ownership-scoped query shared by JSON history and CSV export."""
        owned_accounts = db.query(BankAccount.account_no).filter(
            BankAccount.user_email == email
        ).subquery()

        sender_is_owned = Transaction.sender_account_no.in_(owned_accounts)
        receiver_is_owned = Transaction.receiver_account_no.in_(owned_accounts)
        query = db.query(Transaction).filter(or_(sender_is_owned, receiver_is_owned))

        if filters.date_from:
            start = datetime.combine(filters.date_from, time.min)
            query = query.filter(Transaction.created_at >= start)
        if filters.date_to:
            # Exclusive next-day boundary includes every timestamp on date_to.
            end = datetime.combine(filters.date_to + timedelta(days=1), time.min)
            query = query.filter(Transaction.created_at < end)
        if filters.min_amount is not None:
            query = query.filter(Transaction.amount >= filters.min_amount)
        if filters.max_amount is not None:
            query = query.filter(Transaction.amount <= filters.max_amount)
        if filters.status:
            query = query.filter(Transaction.status == filters.status)
        if filters.transaction_type == "SENT":
            query = query.filter(sender_is_owned)
        elif filters.transaction_type == "RECEIVED":
            query = query.filter(receiver_is_owned)
        if filters.search:
            term = f"%{filters.search.strip()}%"
            query = query.filter(or_(
                Transaction.note.ilike(term),
                Transaction.category.ilike(term),
                Transaction.sender_email.ilike(term),
                Transaction.receiver_email.ilike(term),
                Transaction.sender_account_no.ilike(term),
                Transaction.receiver_account_no.ilike(term),
            ))
        return query

    @staticmethod
    def _history_item(txn: Transaction) -> dict:
        return {
            "id": txn.id,
            "sender_email": txn.sender_email,
            "receiver_email": txn.receiver_email,
            "sender_account_no": txn.sender_account_no,
            "receiver_account_no": txn.receiver_account_no,
            "amount": txn.amount,
            "category": txn.category,
            "status": txn.status,
            "note": txn.note,
            "created_at": txn.created_at,
        }

    def get_history(self, email: str, db: Session, filters: TransactionHistoryFilters):
        query = self._build_history_query(email, db, filters)
        total = query.order_by(None).count()
        rows = query.order_by(
            Transaction.created_at.desc(), Transaction.id.desc()
        ).offset((filters.page - 1) * filters.limit).limit(filters.limit).all()
        pages = (total + filters.limit - 1) // filters.limit
        return {
            "items": [self._history_item(txn) for txn in rows],
            "page": filters.page,
            "limit": filters.limit,
            "total": total,
            "pages": pages,
        }

    def export_history(self, email: str, db: Session, filters: TransactionHistoryFilters):
        # Export intentionally ignores page/limit and exports every matching row.
        export_filters = filters.model_copy(update={"page": 1, "limit": 100})
        rows = self._build_history_query(email, db, export_filters).order_by(
            Transaction.created_at.desc(), Transaction.id.desc()
        ).all()
        return [self._history_item(txn) for txn in rows]
