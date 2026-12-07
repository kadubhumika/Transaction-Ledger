
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend import core
from backend.bank_account_models import BankAccount
from backend.beneficiary_models import Beneficiary, TransactionPIN
from backend.models import User


MAX_PIN_ATTEMPTS = 5
PIN_LOCKOUT_MINUTES = 15


def utc_now():
    return datetime.now(timezone.utc)


def _as_utc(value):
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


class BeneficiaryService:

    def create_beneficiary(
        self,
        db: Session,
        owner_email: str,
        recipient_email: str,
        nickname: str | None = None,
    ):
        recipient_email = recipient_email.strip().lower()
        owner_email = owner_email.strip().lower()

        if recipient_email == owner_email:
            raise HTTPException(400, "Cannot add yourself as a beneficiary")

        recipient = db.query(User).filter(
            User.email == recipient_email
        ).first()

        if not recipient:
            raise HTTPException(404, "Recipient user not found")

        active_account = db.query(BankAccount).filter(
            BankAccount.user_email == recipient_email,
            BankAccount.account_status == "ACTIVE",
        ).first()

        if not active_account:
            raise HTTPException(
                400,
                "Recipient does not have an active bank account",
            )

        beneficiary = Beneficiary(
            owner_email=owner_email,
            recipient_email=recipient_email,
            nickname=nickname,
        )

        db.add(beneficiary)

        try:
            db.commit()
            db.refresh(beneficiary)
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(
                409,
                "This beneficiary already exists",
            ) from exc

        return beneficiary

    def list_beneficiaries(self, db: Session, owner_email: str):
        return (
            db.query(Beneficiary)
            .filter(Beneficiary.owner_email == owner_email)
            .order_by(Beneficiary.id.desc())
            .all()
        )

    def delete_beneficiary(
        self,
        db: Session,
        owner_email: str,
        beneficiary_id: int,
    ):
        beneficiary = db.query(Beneficiary).filter(
            Beneficiary.id == beneficiary_id,
            Beneficiary.owner_email == owner_email,
        ).first()

        if not beneficiary:
            raise HTTPException(404, "Beneficiary not found")

        db.delete(beneficiary)
        db.commit()

        return {"message": "Beneficiary deleted successfully"}

    def setup_pin(self, db: Session, user_email: str, pin: str):
        existing = db.query(TransactionPIN).filter(
            TransactionPIN.user_email == user_email
        ).first()

        if existing:
            raise HTTPException(
                409,
                "Transaction PIN is already configured",
            )

        record = TransactionPIN(
            user_email=user_email,
            pin_hash=core.hash_password(pin),
            failed_attempts=0,
            locked_until=None,
        )

        db.add(record)

        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(
                409,
                "Transaction PIN is already configured",
            ) from exc

        return {"message": "Transaction PIN configured successfully"}

    def _verify_pin_record(
        self,
        db: Session,
        user_email: str,
        pin: str,
    ):
        record = db.execute(
            select(TransactionPIN)
            .where(TransactionPIN.user_email == user_email)
            .with_for_update()
        ).scalar_one_or_none()

        if not record:
            raise HTTPException(
                400,
                "Transaction PIN has not been configured",
            )

        now = utc_now()

        if record.locked_until:
            if _as_utc(record.locked_until) > now:
                remaining = int(
                    (_as_utc(record.locked_until) - now).total_seconds()
                )
                db.rollback()
                raise HTTPException(
                    423,
                    detail={
                        "message": "Transaction PIN is temporarily locked",
                        "retry_after_seconds": remaining,
                    },
                )

            record.failed_attempts = 0
            record.locked_until = None

        if not core.verify_password(pin, record.pin_hash):
            record.failed_attempts += 1

            if record.failed_attempts >= MAX_PIN_ATTEMPTS:
                record.locked_until = now + timedelta(
                    minutes=PIN_LOCKOUT_MINUTES
                )

            attempts = record.failed_attempts
            locked = record.locked_until is not None

            # Commit before raising so the failed attempt persists.
            db.commit()

            if locked:
                raise HTTPException(
                    423,
                    "Too many incorrect PIN attempts. Try again after 15 minutes.",
                )

            raise HTTPException(
                401,
                detail={
                    "message": "Incorrect transaction PIN",
                    "attempts_remaining": MAX_PIN_ATTEMPTS - attempts,
                },
            )

        record.failed_attempts = 0
        record.locked_until = None
        db.commit()

        return True

    def verify_pin(self, db: Session, user_email: str, pin: str):
        return self._verify_pin_record(db, user_email, pin)

    def change_pin(
        self,
        db: Session,
        user_email: str,
        current_pin: str,
        new_pin: str,
    ):
        self._verify_pin_record(db, user_email, current_pin)

        record = db.query(TransactionPIN).filter(
            TransactionPIN.user_email == user_email
        ).first()

        if not record:
            raise HTTPException(404, "Transaction PIN not found")

        record.pin_hash = core.hash_password(new_pin)
        record.failed_attempts = 0
        record.locked_until = None

        db.commit()

        return {"message": "Transaction PIN changed successfully"}
