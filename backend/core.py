import base64
import hashlib
import hmac
import re
import random

from datetime import datetime, timedelta, timezone

import bcrypt
import jwt  # PyJWT


# ---------------------------------------------------------------------------
# JWT configuration
# ---------------------------------------------------------------------------
from backend.config import settings

SECRET_KEY = settings.SECRET_KEY.get_secret_value()

# Pinned in code on purpose. If the algorithm came from an env var / the token
# header, an attacker could pick a weaker one (the classic "alg: none" attack).
ALGORITHM = "HS256"

ACCESS_TOKEN_EXPIRE_MINUTES = settings.ACCESS_TOKEN_EXPIRE_MINUTES


def validate_password(password):

    # 72+ is bcrypt's limit territory and very long inputs are a CPU-DoS
    # vector (every login hashes the input), so cap it.
    if len(password) < 8 or len(password) > 128:
        return False

    if not re.search(r"[A-Z]", password):
        return False

    if not re.search(r"[a-z]", password):
        return False

    if not re.search(r"[0-9]", password):
        return False

    return True


def validate_accountNo(accountNo):

    acc_str = str(accountNo)

    if not acc_str.isnumeric():
        return False, "Account number must contain only digits."

    if not (5 <= len(acc_str) <= 17):
        return False, "Account number must be between 5 and 17 digits."

    return True, "Valid account number."



def validate_aadhaar(aadhaar):

    return len(aadhaar) == 12 and aadhaar.isdigit()


# ---------------------------------------------------------------------------
# Password hashing (bcrypt)
# ---------------------------------------------------------------------------
# cost 12 = 2^12 key-expansion rounds (~250 ms). Raise it as hardware gets faster.
BCRYPT_ROUNDS = settings.BCRYPT_ROUNDS

# Old accounts were stored as "hashed_" + plain password (not a hash at all).
# We still recognise that format ONLY so those users can log in once and get
# upgraded to bcrypt automatically (see AuthService.login).
LEGACY_PREFIX = "hashed_"


def _prepare(password: str) -> bytes:
    """bcrypt only uses the first 72 BYTES of its input (and bcrypt 5.x raises an
    error above that). Pre-hashing with SHA-256 + base64 always gives 44 bytes, so
    long passwords work and no character is silently ignored."""
    digest = hashlib.sha256(password.encode("utf-8")).digest()
    return base64.b64encode(digest)


def hash_password(password: str) -> str:
    """Return a salted bcrypt hash like '$2b$12$...' (60 chars). The salt is
    random and stored inside the hash, so the same password hashes differently
    every time."""
    return bcrypt.hashpw(
        _prepare(password), bcrypt.gensalt(rounds=BCRYPT_ROUNDS)
    ).decode("ascii")


def is_legacy_hash(stored) -> bool:
    return bool(stored) and stored.startswith(LEGACY_PREFIX)


def verify_password(password: str, stored) -> bool:
    """True if `password` matches the stored value. Never raises."""
    if not stored:
        return False

    if is_legacy_hash(stored):
        # compare_digest = constant-time comparison (no timing leak)
        return hmac.compare_digest(
            stored.encode("utf-8"), (LEGACY_PREFIX + password).encode("utf-8")
        )

    try:
        return bcrypt.checkpw(_prepare(password), stored.encode("ascii"))
    except (ValueError, TypeError):  # corrupt / unknown hash format
        return False


def needs_rehash(stored) -> bool:
    """True for legacy values, or bcrypt hashes made with a lower cost than the
    current setting. Call this after a SUCCESSFUL login to upgrade silently."""
    if is_legacy_hash(stored):
        return True
    try:
        return int(stored.split("$")[2]) < BCRYPT_ROUNDS
    except (IndexError, ValueError, AttributeError):
        return True


# Used when the email does not exist, so a login for an unknown user costs the
# same time as a real one (otherwise response time reveals which emails exist).
DUMMY_HASH = hash_password("timing-equaliser-password")


import secrets
import string

def generate_otp(length=6):

    digits = string.digits
    otp = ''.join(secrets.choice(digits) for _ in range(length))
    return otp

def validate_accountNo(account_no):

    return (
        account_no.isdigit()
        and len(account_no) >= 10
    )

def create_jwt(email: str) -> str:
    """Signed access token. sub = who, iat = issued at, exp = expires at."""
    now = datetime.now(timezone.utc)
    payload = {
        "sub": email,
        "iat": now,
        "exp": now + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES),
    }
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def decode_jwt(token: str) -> dict:
    """Return the payload, or raise jwt.PyJWTError (expired, bad signature,
    wrong algorithm, missing claims, ...). Tokens from the old code
    ({"email": ...} with no expiry) are rejected, so everyone logs in once more."""
    return jwt.decode(
        token,
        SECRET_KEY,
        algorithms=[ALGORITHM],                      # allow-list, never read from the token
        options={"require": ["exp", "iat", "sub"]},
    )

# core fule
# here we will create backened engine base model so that we can ad d esaily redis logic + websocket logic to all faetures esaliy
# example
# redis_client = redis logic funcion
# wesocket_client= wesocket logic function
#then now we can direcly user redis_cleint , wesoket_cleint ebrywhere
