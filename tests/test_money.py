"""Phase 5: money is exact (Decimal / NUMERIC(18,2)), validated, and never a float."""
import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from backend import core, pdf_service, scheduler_engine, transfer_core
from backend.bank_account_models import BankAccount
from backend.database import SessionLocal, engine
from backend.fraud_service import FraudService
from backend.models import ScheduledPayment
from backend.money import fmt
from backend.profile_service import ProfileService
from backend.redis_client import redis_client
from backend.transfer_core import TransferError, execute_transfer
from main import app
from tests.db_helpers import balance_of, build_schema, make_user

client = TestClient(app)


@pytest.fixture(scope="session", autouse=True)
def _tables():
    build_schema()


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    with engine.begin() as c:
        c.execute(text("TRUNCATE users, bank_accounts, transactions, "
                       "scheduled_payments RESTART IDENTITY CASCADE"))
    redis_client.flushdb()
    monkeypatch.setattr(transfer_core.fraud, "enabled", False)


def auth(email):
    return {"Authorization": f"Bearer {core.create_jwt(email)}"}


def transfer(sender, receiver, amount):
    db = SessionLocal()
    try:
        return execute_transfer(db, sender_email=sender, receiver_email=receiver,
                                amount=amount, category="t", note="n")
    finally:
        db.close()


def send(sender, receiver, amount):
    return client.post("/send-money", headers={**auth(sender), "Idempotency-Key": str(uuid.uuid4())}, json={
        "receiver_email": receiver, "amount": amount, "category": "food", "note": "n"})


# ======================================================= exactness (the whole point)
def test_floats_really_do_lose_money_but_decimals_do_not():
    total = 0.0
    for _ in range(10):
        total += 0.1
    assert total != 1.0                                 # 0.9999999999999999: the bug we avoid
    make_user("a@x.com", Decimal("1000.00")); make_user("b@x.com", 0)
    for _ in range(10):
        transfer("a@x.com", "b@x.com", Decimal("0.10"))
    assert balance_of("a@x.com") == Decimal("999.00")
    assert balance_of("b@x.com") == Decimal("1.00")     # exactly 1.00, not 0.9999999999999999


def test_point_one_plus_point_two_is_exactly_point_three():
    make_user("a@x.com", 0)
    with SessionLocal() as db:
        ProfileService().add_balance("a@x.com", Decimal("0.10"), db)
    with SessionLocal() as db:
        ProfileService().add_balance("a@x.com", Decimal("0.20"), db)
    assert balance_of("a@x.com") == Decimal("0.30")     # 0.1 + 0.2 == 0.30000000000000004 in floats


def test_100_parallel_one_cent_transfers_are_exact():
    make_user("a@x.com", Decimal("10.00")); make_user("b@x.com", 0)
    with ThreadPoolExecutor(max_workers=32) as pool:
        list(pool.map(lambda _: transfer("a@x.com", "b@x.com", Decimal("0.01")), range(100)))
    assert balance_of("a@x.com") == Decimal("9.00")
    assert balance_of("b@x.com") == Decimal("1.00")


def test_balances_come_back_from_the_database_as_decimal():
    make_user("a@x.com", Decimal("5.50"))
    with SessionLocal() as db:
        acct = db.query(BankAccount).one()
        assert isinstance(acct.balance, Decimal) and acct.balance == Decimal("5.50")


# ======================================================== the transfer core refuses bad money
def test_a_float_is_never_accepted_as_an_amount():
    make_user("a@x.com", 100); make_user("b@x.com", 0)
    with pytest.raises(TypeError):
        transfer("a@x.com", "b@x.com", 10.5)
    assert balance_of("a@x.com") == 100                 # nothing moved


@pytest.mark.parametrize("amount,message", [
    (Decimal("1.005"), "at most 2 decimal places"),
    (Decimal("NaN"), "Invalid amount"),
    (Decimal("Infinity"), "Invalid amount"),
    (Decimal("-0.01"), "positive"),
    (Decimal("0.00"), "positive"),
])
def test_transfer_core_rejects_malformed_amounts(amount, message):
    make_user("a@x.com", 100); make_user("b@x.com", 0)
    with pytest.raises(TransferError) as e:
        transfer("a@x.com", "b@x.com", amount)
    assert message in e.value.payload["error"]
    assert balance_of("a@x.com") == 100


# =============================================================== API validation
@pytest.mark.parametrize("amount", [
    10.555, 0.001, 0, -1, -0.01, "abc", "NaN", "Infinity", "-Infinity",
    10 ** 17,                                            # 18 digits + 2 decimals = too many digits
])
def test_send_money_rejects_invalid_amounts(amount):
    make_user("a@x.com", 1000); make_user("b@x.com", 0)
    r = send("a@x.com", "b@x.com", amount)
    assert r.status_code == 422, (amount, r.text)
    assert balance_of("a@x.com") == 1000 and balance_of("b@x.com") == 0


@pytest.mark.parametrize("amount,expected", [
    (0.01, "0.01"), (10.5, "10.50"), ("10.50", "10.50"), (100, "100.00"),
    (999999999999999.99, None),                          # max sensible size: valid input
])
def test_send_money_accepts_amounts_with_up_to_two_decimals(amount, expected):
    make_user("a@x.com", 1000); make_user("b@x.com", 0)
    r = send("a@x.com", "b@x.com", amount)
    assert r.status_code == 200
    if expected:
        assert r.json()["message"] == "Transaction successful"
        assert balance_of("b@x.com") == Decimal(expected)
    else:
        assert r.json()["error"] == "Insufficient balance"   # valid input, just too big


def test_transfer_with_cents_end_to_end_and_json_stays_a_number():
    make_user("a@x.com", Decimal("1000.00")); make_user("b@x.com", 0)
    assert send("a@x.com", "b@x.com", 10.5).json()["message"] == "Transaction successful"
    assert balance_of("a@x.com") == Decimal("989.50")
    profile = client.get("/profile/a@x.com", headers=auth("a@x.com")).json()
    assert profile["balance"] == 989.5 and isinstance(profile["balance"], (int, float))
    history = client.get("/history/a@x.com", headers=auth("a@x.com")).json()
    assert history["items"][0]["amount"] == 10.5


def test_add_balance_accepts_cents_and_enforces_the_cap():
    make_user("a@x.com", 0)
    h = auth("a@x.com")
    assert client.post("/add-balance", headers=h, json={"amount": 0.5}).json()["updated_balance"] == 0.5
    assert client.post("/add-balance", headers=h, json={"amount": 100000}).status_code == 200   # exactly at the cap
    assert client.post("/add-balance", headers=h, json={"amount": 100000.01}).status_code == 400  # one cent over
    assert client.post("/add-balance", headers=h, json={"amount": 10.555}).status_code == 422
    assert client.post("/add-balance", headers=h, json={"amount": "NaN"}).status_code == 422


def test_fractional_scheduled_payments_now_work():
    """The scheduler used to refuse cents ('Amount must be a whole number')."""
    make_user("a@x.com", Decimal("100.00")); make_user("b@x.com", 0)
    r = client.post("/schedule-payment", headers=auth("a@x.com"), json={
        "receiver_email": "b@x.com", "amount": 12.34, "category": "rent", "note": "n",
        "scheduled_date": "2020-01-01", "scheduled_time": "10:00"})
    assert r.status_code == 200
    with SessionLocal() as db:
        assert db.query(ScheduledPayment).one().amount == Decimal("12.34")
    assert scheduler_engine.execute_scheduled_payments()["completed"] == 1
    assert balance_of("a@x.com") == Decimal("87.66")
    assert balance_of("b@x.com") == Decimal("12.34")


# ================================================================== analytics / cache / pdf
def test_analytics_totals_are_exact_sums():
    make_user("a@x.com", Decimal("100.00")); make_user("b@x.com", 0)
    send("a@x.com", "b@x.com", 10.5)
    send("a@x.com", "b@x.com", 0.25)
    a = client.get("/analytics/a@x.com", headers=auth("a@x.com")).json()
    assert a["total_sent"] == 10.75 and a["monthly_spending"] == 10.75
    assert client.get("/analytics/b@x.com", headers=auth("b@x.com")).json()["total_received"] == 10.75


def test_analytics_for_a_user_without_transactions_is_zero():
    make_user("a@x.com", 0)
    a = client.get("/analytics/a@x.com", headers=auth("a@x.com")).json()
    assert a["total_sent"] == 0 and a["total_received"] == 0 and a["top_category"] == "None"


def test_cached_balance_is_stored_as_an_exact_string():
    make_user("a@x.com", Decimal("1000.00")); make_user("b@x.com", 0)
    send("a@x.com", "b@x.com", 10.5)
    assert redis_client.get("balance:a@x.com") == "989.50"      # (Redis cannot store a Decimal)
    assert redis_client.get("balance:b@x.com") == "10.50"


def test_pdf_statement_formats_amounts_with_two_decimals(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    make_user("a@x.com", Decimal("5000.00")); make_user("b@x.com", 0)
    assert send("a@x.com", "b@x.com", 1234.5).json()["message"] == "Transaction successful"
    seen = []
    real = pdf_service.Paragraph
    monkeypatch.setattr(pdf_service, "Paragraph", lambda t, s: (seen.append(t), real(t, s))[1])
    assert pdf_service.generate_pdf_statement("a@x.com")
    assert any("Rs. 1,234.50" in t for t in seen)
    assert any("Account No:" in t for t in seen)                # this line used to be dropped


def test_fmt_helper():
    assert fmt(Decimal("1234567.5")) == "1,234,567.50"
    assert fmt(0) == "0.00"


# ===================================================================== fraud thresholds
def acct(email, balance):
    return BankAccount(user_email=email, balance=balance)


def test_fraud_half_of_balance_boundary_is_exact():
    f = FraudService(); f.enabled = True
    sender = acct("a@x", Decimal("100.00"))
    assert f.calculate_risk(sender, acct("b@x", 0), Decimal("50.00")) == 20       # new payee only
    sender = acct("c@x", Decimal("100.00"))
    assert f.calculate_risk(sender, acct("d@x", 0), Decimal("50.01")) == 50       # +30: just over 50%


def test_fraud_large_transfer_boundary_is_exact():
    f = FraudService(); f.enabled = True
    big = Decimal("1000000.00")
    assert f.calculate_risk(acct("a@x", big), acct("b@x", 0), Decimal("100000.00")) == 20
    assert f.calculate_risk(acct("c@x", big), acct("d@x", 0), Decimal("100000.01")) == 50


# ============================================================== the schema itself
@pytest.mark.parametrize("table,column", [("bank_accounts", "balance"),
                                          ("transactions", "amount"),
                                          ("scheduled_payments", "amount")])
def test_every_money_column_is_numeric_18_2(table, column):
    with engine.connect() as c:
        row = c.execute(text("SELECT data_type, numeric_precision, numeric_scale "
                             "FROM information_schema.columns WHERE table_name=:t AND column_name=:c"),
                        {"t": table, "c": column}).one()
    assert tuple(row) == ("numeric", 18, 2)


def test_no_float_or_integer_money_left_in_the_models():
    from backend import models, bank_account_models, transaction_models
    from sqlalchemy import Float, Integer
    for model, col in [(bank_account_models.BankAccount, "balance"),
                       (transaction_models.Transaction, "amount"),
                       (models.ScheduledPayment, "amount")]:
        assert not isinstance(getattr(model, col).type, (Float, Integer))
