from fastapi import APIRouter, Depends

from backend.analytics_service import get_user_analytics
from backend.dependencies import get_current_user, require_self
from backend.models import User

router = APIRouter()


@router.get("/analytics/{email}")
def analytics(
    email: str,
    user: User = Depends(get_current_user)
):

    require_self(email, user)

    return get_user_analytics(user.email)
