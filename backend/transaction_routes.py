import csv
import io

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.dependencies import get_current_user, require_self, same_email
from backend.models import User
from backend.transaction_data import SendMoneyData
from backend.transaction_history_schemas import (
    TransactionHistoryFilters,
    TransactionHistoryResponse,
)
from backend.transaction_service import TransactionService

router = APIRouter()
service = TransactionService()


def _filters(
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    date_from: str | None = Query(None),
    date_to: str | None = Query(None),
    min_amount: str | None = Query(None),
    max_amount: str | None = Query(None),
    transaction_type: str | None = Query(None),
    status: str | None = Query(None, min_length=1, max_length=64),
    search: str | None = Query(None, min_length=1, max_length=100),
) -> TransactionHistoryFilters:
    # Pydantic performs date/Decimal parsing and cross-field range validation.
    from fastapi import HTTPException
    from pydantic import ValidationError
    try:
        return TransactionHistoryFilters.model_validate({
            "page": page, "limit": limit, "date_from": date_from,
            "date_to": date_to, "min_amount": min_amount,
            "max_amount": max_amount, "transaction_type": transaction_type,
            "status": status, "search": search,
        })
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.errors()) from exc


@router.post("/send-money")
async def send_money(
    data: SendMoneyData,
    idempotency_key: str | None = Header(None, alias="Idempotency-Key", min_length=8, max_length=128),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """A client must reuse the same key when retrying the same transfer."""
    if idempotency_key is None or not idempotency_key.strip():
        raise HTTPException(status_code=428, detail="Idempotency-Key header is required")
    idempotency_key = idempotency_key.strip()

    if data.sender_email:
        require_self(data.sender_email, user)
    data.sender_email = user.email

    if same_email(data.receiver_email, user.email):
        raise HTTPException(status_code=400, detail="Cannot send money to yourself")

    return await service.send_money(data, db, idempotency_key)


@router.get("/history/{email}", response_model=TransactionHistoryResponse)
def get_history(
    email: str,
    filters: TransactionHistoryFilters = Depends(_filters),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_self(email, user)
    return service.get_history(user.email, db, filters)


def _safe_csv_cell(value):
    """Neutralize spreadsheet formulas, including values with leading whitespace."""
    if value is None:
        return ""
    value = str(value)
    probe = value.lstrip("\\t\\r\\n ")
    if probe.startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


@router.get("/history/{email}/export")
def export_history(
    email: str,
    filters: TransactionHistoryFilters = Depends(_filters),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_self(email, user)
    rows = service.export_history(user.email, db, filters)
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    columns = [
        "id", "created_at", "sender_email", "receiver_email",
        "sender_account_no", "receiver_account_no", "amount",
        "category", "status", "note",
    ]
    writer.writerow(columns)
    for row in rows:
        writer.writerow([_safe_csv_cell(row.get(column)) for column in columns])
    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=transaction-history.csv"},
    )
