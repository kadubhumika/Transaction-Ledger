
import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from backend.core import decode_jwt
from backend.database import SessionLocal
from backend.models import User

# auto_error=False so a missing header gives a proper 401 (the default is 403)
bearer_scheme = HTTPBearer(auto_error=False)


def _unauthorized(detail="Not authenticated"):
    return HTTPException(
        status_code=401,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def authenticate_token(token: str, db: Session) -> User:
    """Token string -> User row. Shared by HTTP routes and the WebSocket."""
    try:
        payload = decode_jwt(token)
    except jwt.ExpiredSignatureError:
        raise _unauthorized("Session expired, please log in again")
    except jwt.PyJWTError:
        raise _unauthorized("Invalid token")

    user = db.query(User).filter(User.email == payload["sub"]).first()
    if not user:                       # e.g. account deleted after the token was issued
        raise _unauthorized("Invalid token")
    return user


def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
) -> User:
    if credentials is None:
        raise _unauthorized()

    # A SHORT-LIVED session of its own, closed before the route runs.
    # If this used the request's get_db session, every in-flight request would
    # keep a database connection checked out from the moment it is authenticated
    # until it finishes. Under load that exhausts the pool, and the threads that
    # would let those requests finish are all stuck waiting for a connection
    # (a pool/threadpool deadlock that ends in 30 s timeouts).
    db = SessionLocal()
    try:
        return authenticate_token(credentials.credentials, db)
    finally:
        db.close()        # the returned User stays readable (detached)


def same_email(a: str, b: str) -> bool:
    return (a or "").strip().lower() == (b or "").strip().lower()


def require_self(email: str, user: User) -> None:
    """Ownership check: 403 if the resource's email is not the caller's."""
    if not same_email(email, user.email):
        raise HTTPException(status_code=403, detail="You can only access your own data")
