"""Authentication service: password login, OTP issuance and verification."""
import hashlib
import hmac
import logging

from fastapi import HTTPException
from redis.exceptions import RedisError
from sqlalchemy.orm import Session

from backend.auth import SignupValidator
from backend.bank_account_models import BankAccount
from backend.config import settings
from backend.core import (
    DUMMY_HASH,
    create_jwt,
    generate_otp,
    hash_password,
    needs_rehash,
    verify_password,
)
from backend.email_service import send_email_otp
from backend.models import User
from backend.redis_client import (
    consume_otp,
    delete_otp,
    hit_rate_limit,
    store_otp,
    check_login_failures,
    record_login_failure,
    clear_login_failures,
)

logger = logging.getLogger(__name__)

OTP_TTL_SECONDS = 300
OTP_MAX_ATTEMPTS = 5
OTP_ISSUE_LIMIT = 3
OTP_ISSUE_WINDOW_SECONDS = 15 * 60
LOGIN_FAILURE_LIMIT = 10
LOGIN_FAILURE_WINDOW_SECONDS = 15 * 60

validator = SignupValidator()


def _normal_email(email: str) -> str:
    return email.strip().lower()


def _otp_digest(email: str, otp: str) -> str:
    """Keyed digest: Redis never stores the six-digit OTP in plaintext."""
    secret = settings.SECRET_KEY.get_secret_value().encode("utf-8")
    message = f"{_normal_email(email)}:{otp}".encode("utf-8")
    return hmac.new(secret, message, hashlib.sha256).hexdigest()


class AuthService:
    def signup(self, data, db: Session):
        valid, message = validator.validate(data)
        if not valid:
            raise HTTPException(status_code=400, detail=message)

        if db.query(User).filter(User.email.ilike(_normal_email(data.email))).first():
            raise HTTPException(
                status_code=409,
                detail="This email is already registered. Please log in instead.",
            )
        if db.query(BankAccount).filter(BankAccount.account_no == data.account_no).first():
            raise HTTPException(
                status_code=409,
                detail="This account number is already registered.",
            )

        user = User(
            name=data.name,
            email=data.email,
            password=hash_password(data.password),
            phone_no=data.phone_no,
            aadhaar_no=data.aadhaar_no,
        )

        try:
            db.add(user)
            account = BankAccount(
                user_email=data.email,
                bank_name=data.bank_name,
                account_no=data.account_no,
                balance=0,
                is_active=True,
            )
            db.add(account)
            db.commit()
            db.refresh(user)
            return {"message": "Signup successful"}
        except Exception:
            db.rollback()
            logger.exception("Signup database operation failed")
            raise HTTPException(status_code=409, detail="Unable to create account")

    def login(self, data, db: Session, client_ip: str = "unknown"):
        normalized_email = _normal_email(data.email)

        # Check the failed-login limit before performing password verification.
        try:
            allowed, retry_after = check_login_failures(
                normalized_email,
                client_ip,
                limit=LOGIN_FAILURE_LIMIT,
            )
        except RedisError:
            logger.exception("Redis unavailable while checking login failures")
            raise HTTPException(
                status_code=503,
                detail="Authentication service temporarily unavailable",
            ) from None

        if not allowed:
            raise HTTPException(
                status_code=429,
                detail="Too many failed login attempts. Please try again later.",
                headers={"Retry-After": str(retry_after)},
            )

        user = (
            db.query(User)
            .filter(User.email.ilike(normalized_email))
            .first()
        )

        # Keep the same password-check path for unknown and known emails.
        password_ok = verify_password(
            data.password,
            user.password if user else DUMMY_HASH,
        )

        if not user or not password_ok:
            try:
                count, retry_after = record_login_failure(
                    normalized_email,
                    client_ip,
                    window_seconds=LOGIN_FAILURE_WINDOW_SECONDS,
                )
            except RedisError:
                logger.exception("Redis unavailable while recording failed login")
                raise HTTPException(
                    status_code=503,
                    detail="Authentication service temporarily unavailable",
                ) from None

            if count >= LOGIN_FAILURE_LIMIT:
                raise HTTPException(
                    status_code=429,
                    detail="Too many failed login attempts. Please try again later.",
                    headers={"Retry-After": str(retry_after)},
                )

            raise HTTPException(
                status_code=401,
                detail="Invalid email or password",
            )

        # A correct password clears this email/IP combination's failed attempts.
        try:
            clear_login_failures(normalized_email, client_ip)
        except RedisError:
            logger.exception("Redis unavailable while clearing login failures")
            raise HTTPException(
                status_code=503,
                detail="Authentication service temporarily unavailable",
            ) from None

        if needs_rehash(user.password):
            user.password = hash_password(data.password)
            db.commit()

        # Existing OTP issuance protection remains unchanged.
        try:
            allowed, retry_after = hit_rate_limit(
                "otp-issue-email",
                normalized_email,
                limit=OTP_ISSUE_LIMIT,
                window_seconds=OTP_ISSUE_WINDOW_SECONDS,
            )

            if not allowed:
                raise HTTPException(
                    status_code=429,
                    detail="Too many login codes requested. Please try again later.",
                    headers={"Retry-After": str(retry_after)},
                )

            otp = generate_otp()

            store_otp(
                user.email,
                _otp_digest(user.email, otp),
                ttl_seconds=OTP_TTL_SECONDS,
            )

        except HTTPException:
            raise
        except RedisError:
            logger.exception("Redis unavailable while issuing login OTP")
            raise HTTPException(
                status_code=503,
                detail="Authentication service temporarily unavailable",
            ) from None

        try:
            delivered = send_email_otp(user.email, otp)
        except Exception:
            logger.exception("Unexpected OTP email delivery error")
            delivered = False

        if delivered is not True:
            try:
                delete_otp(user.email)
            except RedisError:
                logger.exception("Could not clear OTP after email delivery failure")

            raise HTTPException(
                status_code=503,
                detail="Unable to send verification code. Please try again later.",
            )

        return {"message": "OTP sent"}

    async def verify_otp(self, data, db: Session):
        user = (
            db.query(User)
            .filter(User.email.ilike(_normal_email(data.email)))
            .first()
        )
        if not user:
            raise HTTPException(status_code=401, detail="Invalid or expired OTP")

        try:
            result = consume_otp(
                user.email,
                _otp_digest(user.email, data.otp),
                ttl_seconds=OTP_TTL_SECONDS,
                max_attempts=OTP_MAX_ATTEMPTS,
            )
        except RedisError:
            logger.exception("Redis unavailable while verifying login OTP")
            raise HTTPException(
                status_code=503,
                detail="Authentication service temporarily unavailable",
            ) from None

        if result == 0:
            raise HTTPException(status_code=401, detail="Invalid or expired OTP")
        if result == -1:
            raise HTTPException(status_code=401, detail="Invalid OTP")
        if result == -2:
            raise HTTPException(
                status_code=429,
                detail="Too many incorrect OTP attempts. Request a new code.",
            )
        if result != 1:
            logger.error("Unexpected OTP verification result")
            raise HTTPException(status_code=503, detail="Authentication service error")

        # OTP is already consumed atomically. If the DB commit fails, the user
        # must request a new OTP; the consumed code can never be replayed.
        try:
            user.is_verified = True
            db.commit()
        except Exception:
            db.rollback()
            logger.exception("Could not persist OTP verification")
            raise HTTPException(
                status_code=500,
                detail="Unable to complete verification. Please request a new code.",
            ) from None

        return {
            "message": "OTP verified",
            "token": create_jwt(user.email),
            "email": user.email,
        }
