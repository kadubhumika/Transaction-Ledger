from fastapi import APIRouter, Depends, HTTPException, Request
from redis.exceptions import RedisError
from sqlalchemy.orm import Session

from backend.data_class import LoginData, OTPVerifyData, SignupData
from backend.database import get_db
from backend.dependencies import get_current_user
from backend.models import User
from backend.redis_client import hit_rate_limit
from backend.service import AuthService

service = AuthService()
auth_router = APIRouter(prefix="/auth")

# IP limits are deliberately higher than the per-email OTP attempt limit.
# The per-email issuance limit (3/15 min) and verification attempt limit (5/OTP)
# are enforced inside AuthService and Redis.
LOGIN_IP_LIMIT = 30
VERIFY_IP_LIMIT = 30
AUTH_IP_WINDOW_SECONDS = 10 * 60


def _enforce_ip_limit(request: Request, scope: str, limit: int) -> None:
    client_host = request.client.host if request.client else "unknown"
    try:
        allowed, retry_after = hit_rate_limit(
            scope,
            client_host,
            limit=limit,
            window_seconds=AUTH_IP_WINDOW_SECONDS,
        )
    except RedisError:
        # Fail closed: do not silently disable auth rate limits if Redis is down.
        raise HTTPException(
            status_code=503,
            detail="Authentication service temporarily unavailable",
        ) from None

    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="Too many requests. Please try again later.",
            headers={"Retry-After": str(retry_after)},
        )


@auth_router.post("/signup")
def signup(data: SignupData, db: Session = Depends(get_db)):
    return service.signup(data, db)


@auth_router.post("/login")
def login(
    data: LoginData,
    request: Request,
    db: Session = Depends(get_db),
):
    _enforce_ip_limit(request, "login-ip", LOGIN_IP_LIMIT)
    client_ip = request.client.host if request.client else "unknown"
    return service.login(data, db, client_ip=client_ip)


@auth_router.post("/verify-otp")
async def verify_otp(
    data: OTPVerifyData,
    request: Request,
    db: Session = Depends(get_db),
):
    _enforce_ip_limit(request, "verify-otp-ip", VERIFY_IP_LIMIT)
    return await service.verify_otp(data, db)


@auth_router.get("/me")
def me(user: User = Depends(get_current_user)):
    return {"email": user.email, "name": user.name}
