"""Phase 4 transaction-history API tests (PostgreSQL test DB required)."""
from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from backend.bank_account_models import BankAccount
from backend.database import SessionLocal, engine
from backend.dependencies import get_current_user
from backend.models import User
from backend.transaction_models import Transaction
from main import app
from backend.transaction_routes import _safe_csv_cell
from tests.db_helpers import build_schema


@pytest.fixture(scope="session", autouse=True)
def _schema():
    build_schema()


@pytest.fixture(autouse=True)
def _clean():
    with engine.begin() as conn:
        conn.execute(text(
            "TRUNCATE recurring_payment_occurrences, recurring_payments, journal_entries, "
            "journal_batches, ledger_accounts, transfer_holds, transactions, bank_accounts, "
            "users RESTART IDENTITY CASCADE"
        ))
    yield


@pytest.fixture
def history_data():
    with SessionLocal() as db:
        owner = User(name="Owner", email="owner@example.com", password="x",
                     phone_no="1", aadhaar_no="111111111111")
        other = User(name="Other", email="other@example.com", password="x",
                     phone_no="2", aadhaar_no="222222222222")
        db.add_all([owner, other])
        db.flush()
        a1 = BankAccount(user_email=owner.email, bank_name="SBI", account_no="OWN-1",
                         balance=Decimal("1000"), is_active=True)
        a2 = BankAccount(user_email=owner.email, bank_name="HDFC", account_no="OWN-2",
                         balance=Decimal("1000"), is_active=False)
        b1 = BankAccount(user_email=other.email, bank_name="ICICI", account_no="OTHER-1",
                         balance=Decimal("1000"), is_active=True)
        db.add_all([a1, a2, b1])
        db.flush()
        base = datetime(2026, 5, 1, 12, 0)
        rows = [
            Transaction(sender_email=owner.email, receiver_email=other.email,
                sender_account_no=a1.account_no, receiver_account_no=b1.account_no,
                amount=Decimal("100.00"), category="rent", status="Sucessfull Transaction",
                note="May rent", created_at=base),
            Transaction(sender_email=other.email, receiver_email=owner.email,
                sender_account_no=b1.account_no, receiver_account_no=a2.account_no,
                amount=Decimal("250.00"), category="salary", status="Sucessfull Transaction",
                note="Monthly salary", created_at=base + timedelta(days=1)),
            Transaction(sender_email=owner.email, receiver_email=other.email,
                sender_account_no=a1.account_no, receiver_account_no=b1.account_no,
                amount=Decimal("500.00"), category="shopping", status="FAILED",
                note="Online order", created_at=base),
        ]
        db.add_all(rows)
        db.commit()
        db.refresh(owner)
        return owner


@pytest.fixture
def client(history_data):
    app.dependency_overrides[get_current_user] = lambda: history_data
    test_client = TestClient(app)  # no context manager: do not start background schedulers
    yield test_client
    test_client.close()
    app.dependency_overrides.pop(get_current_user, None)



def test_pagination_and_deterministic_sorting(client, history_data):
    r = client.get(f"/history/{history_data.email}?page=1&limit=2")
    assert r.status_code == 200, r.text

    body = r.json()
    assert (body["page"], body["limit"], body["total"], body["pages"]) == (1, 2, 3, 2)

    all_items = client.get(
        f"/history/{history_data.email}?page=1&limit=10"
    ).json()["items"]

    # Rent and Shopping have the same created_at timestamp.
    tied_items = [
        item for item in all_items
        if item["created_at"] == "2026-05-01T12:00:00"
    ]

    assert len(tied_items) == 2
    assert tied_items[0]["id"] > tied_items[1]["id"]

    # Verify stable ordering across pages.
    page_2 = client.get(
        f"/history/{history_data.email}?page=2&limit=2"
    ).json()["items"]

    assert len(page_2) == 1

    # Page 2 must contain the third item from the complete ordered result.
    assert page_2[0]["id"] == all_items[2]["id"]

    # Ensure records do not overlap across pages.
    assert not {
        item["id"] for item in body["items"]
    }.intersection({
        item["id"] for item in page_2
    })



def test_all_owned_accounts_are_included(client, history_data):
    r = client.get(f"/history/{history_data.email}")
    assert r.status_code == 200
    assert r.json()["total"] == 3


def test_date_amount_type_status_and_search_filters(client, history_data):
    base = f"/history/{history_data.email}"
    assert client.get(base + "?date_from=2026-05-02&date_to=2026-05-02").json()["total"] == 1
    assert client.get(base + "?min_amount=200&max_amount=300").json()["total"] == 1
    assert client.get(base + "?transaction_type=RECEIVED").json()["total"] == 1
    assert client.get(base + "?transaction_type=SENT").json()["total"] == 2
    assert client.get(base + "?status=FAILED").json()["total"] == 1
    assert client.get(base + "?search=salary").json()["total"] == 1


def test_other_users_history_is_forbidden(client):
    assert client.get("/history/someone-else@example.com").status_code == 403


def test_csv_uses_same_filters_and_neutralizes_formula_values(client, history_data):
    response = client.get(f"/history/{history_data.email}/export?search=rent")
    assert response.status_code == 200
    assert "text/csv" in response.headers["content-type"]
    assert "May rent" in response.text
    assert "salary" not in response.text


def test_csv_formula_injection_guard():
    for dangerous in ("=1+1", "+SUM(A1:A2)", "-1+2", "@SUM(A1)", "  =1+1"):
        assert _safe_csv_cell(dangerous).startswith("'")
    assert _safe_csv_cell("ordinary text") == "ordinary text"
