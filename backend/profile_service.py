from sqlalchemy import update
from sqlalchemy.orm import Session
from backend.models import User
from backend.bank_account_models import BankAccount
from backend.redis_client import redis_client


class ProfileService:

    def get_profile(self, email, db: Session):
        user = db.query(User).filter(User.email == email).first()

        account = db.query(BankAccount).filter(
            BankAccount.user_email == email,
            BankAccount.is_active == True
        ).first()

        if not user:
            return {"error": "User not found"}

        return {
            "name": user.name,
            "email": user.email,
            "phone_no": user.phone_no,
            "bank_name": account.bank_name if account else None,
            "account_no": account.account_no if account else None,
            "balance": account.balance if account else 0,
            "is_verified": user.is_verified
        }

    def update_profile(self, email, data, db: Session):

        user = db.query(User).filter(User.email == email).first()

        if not user:
            return {"error": "User not found"}

        user.name = data.name
        user.phone_no = data.phone_no
        user.bank_name = data.bank_name

        db.commit()

        return {"message": "Profile updated successfully"}


    def add_balance(self, email, amount, db: Session):
        from decimal import Decimal
        from uuid import uuid4
        from sqlalchemy import select, update
        from backend.ledger_service import post_deposit

        amount = Decimal(str(amount))
        if (
            not amount.is_finite()
            or amount <= 0
            or amount != amount.quantize(Decimal("0.01"))
        ):
            return {"error": "Amount must be positive with at most 2 decimal places"}

        # Read account without locking it.
        account = db.execute(
            select(BankAccount).where(
                BankAccount.user_email == email,
                BankAccount.is_active.is_(True),
            )
        ).scalar_one_or_none()

        if not account:
            return {"error": "Active account not found"}

        try:
            # Atomic increment: applies to the latest committed balance.
            new_balance = db.execute(
                update(BankAccount)
                .where(BankAccount.id == account.id)
                .values(balance=BankAccount.balance + amount)
                .returning(BankAccount.balance)
                .execution_options(synchronize_session=False)
            ).scalar_one()

            # Keep the ORM object synchronized.
            account.balance = new_balance
            db.flush()

            # Deposit and ledger posting commit together.
            post_deposit(
                db,
                reference=str(uuid4()),
                account=account,
                amount=amount,
            )

            db.commit()

        except Exception:
            db.rollback()
            raise

        for key in redis_client.scan_iter("search:*"):
            redis_client.delete(key)

        from backend.redis_cache import RedisCache
        cache = RedisCache()
        cache.delete_cache(f"profile:{email}")
        cache.save_balance(email, new_balance)

        try:
            from backend.websocket_pubsub import publish_notification
            publish_notification(email, f"₹{amount} added to your account")
            publish_notification(email, f"Balance: {new_balance}")
        except Exception:
            __import__("logging").getLogger("ledger.profile").exception("add-balance notification failed for %s", email)

        return {
            "message": "Balance added successfully",
            "updated_balance": new_balance,
        }