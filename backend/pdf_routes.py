from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse

from backend.dependencies import get_current_user, require_self
from backend.models import User
from backend.pdf_service import generate_pdf_statement

router = APIRouter()


@router.get("/download-statement/{email}")
def download_statement(
    email: str,
    user: User = Depends(get_current_user)
):

    require_self(email, user)

    filename = generate_pdf_statement(user.email)

    if not filename:        # no active account (this used to crash with a 500)
        raise HTTPException(status_code=404, detail="No active account found")

    return FileResponse(
        path=filename,
        media_type='application/pdf',
        filename=filename
    )
