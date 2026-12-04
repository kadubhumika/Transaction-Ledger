"""Shared Redis client and atomic authentication-security operations."""
import hashlib

import redis
from redis.exceptions import RedisError

from backend.config import settings

redis_client = redis.Redis.from_url(
    settings.REDIS_URL.get_secret_value(),
    decode_responses=True,
    socket_connect_timeout=3,
    socket_timeout=3,
    health_check_interval=30,
)

# All state transitions happen inside Redis, not as separate GET/INCR/DEL calls.
_CONSUME_OTP_SCRIPT = """
local saved = redis.call('GET', KEYS[1])
if not saved then
    return 0
end

if saved == ARGV[1] then
    redis.call('DEL', KEYS[1], KEYS[2])
    return 1
end

local attempts = redis.call('INCR', KEYS[2])
if attempts == 1 then
    redis.call('EXPIRE', KEYS[2], tonumber(ARGV[2]))
end

if attempts >= tonumber(ARGV[3]) then
    redis.call('DEL', KEYS[1])
    return -2
end

return -1
"""

_RATE_LIMIT_SCRIPT = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then
    redis.call('EXPIRE', KEYS[1], tonumber(ARGV[1]))
end
local ttl = redis.call('TTL', KEYS[1])
return {count, ttl}
"""


def _email_key_part(email: str) -> str:
    normalized = (email or "").strip().lower()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def otp_storage_keys(email: str) -> tuple[str, str]:
    """Return opaque Redis keys; raw email addresses are not stored in key names."""
    digest = _email_key_part(email)
    return f"auth:otp:{digest}", f"auth:otp-attempts:{digest}"


def store_otp(email: str, otp_digest: str, ttl_seconds: int = 300) -> None:
    """Store an OTP digest and clear attempts from any previous challenge."""
    otp_key, attempts_key = otp_storage_keys(email)
    with redis_client.pipeline(transaction=True) as pipe:
        pipe.setex(otp_key, ttl_seconds, otp_digest)
        pipe.delete(attempts_key)
        pipe.execute()


def delete_otp(email: str) -> None:
    otp_key, attempts_key = otp_storage_keys(email)
    redis_client.delete(otp_key, attempts_key)


def consume_otp(
    email: str,
    candidate_digest: str,
    *,
    ttl_seconds: int = 300,
    max_attempts: int = 5,
) -> int:
    """Atomically verify and consume an OTP.

    Returns:
      1  = valid; OTP consumed
      0  = missing/expired
     -1  = wrong OTP; attempts remain
     -2  = wrong OTP; maximum attempts reached and OTP invalidated
    """
    otp_key, attempts_key = otp_storage_keys(email)
    return int(
        redis_client.eval(
            _CONSUME_OTP_SCRIPT,
            2,
            otp_key,
            attempts_key,
            candidate_digest,
            ttl_seconds,
            max_attempts,
        )
    )


def hit_rate_limit(
    scope: str,
    identity: str,
    *,
    limit: int,
    window_seconds: int,
) -> tuple[bool, int]:
    """Atomically increment a fixed-window limit.

    Returns (allowed, retry_after_seconds). The identity is hashed before
    becoming part of the Redis key.
    """
    identity_hash = hashlib.sha256(
        (identity or "unknown").encode("utf-8")
    ).hexdigest()
    key = f"auth:rate:{scope}:{identity_hash}"
    count, ttl = redis_client.eval(
        _RATE_LIMIT_SCRIPT,
        1,
        key,
        window_seconds,
    )
    count, ttl = int(count), max(int(ttl), 1)
    return count <= limit, ttl


__all__ = [
    "redis_client",
    "RedisError",
    "store_otp",
    "delete_otp",
    "consume_otp",
    "hit_rate_limit",
    "otp_storage_keys",
]
