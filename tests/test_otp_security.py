"""Phase 6 OTP security integration tests.

These tests use the isolated TEST_DATABASE_URL and TEST_REDIS_URL configured
by tests/conftest.py. Never point them at production or your normal dev DB.
"""
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from backend import service as service_module
from backend.database import engine
from backend.redis_client import consume_otp, delete_otp, redis_client, store_otp
from backend.service import _otp_digest
from main import app
from tests.db_helpers import build_schema


@pytest.fixture(scope="session", autouse=True)
def _schema():
    build_schema()


@pytest.fixture(autouse=True)
def _clean():
    with engine.begin() as connection:
        connection.execute(
            text(
                "TRUNCATE users, bank_accounts, transactions, "
                "scheduled_payments RESTART IDENTITY CASCADE"
            )
        )
    redis_client.flushdb()


@pytest.fixture
def client():
    return TestClient(app)


def _create_user(client, email="otp-user@example.com"):
    signup = client.post(
        "/auth/signup",
        json={
            "name": "OTP User",
            "email": email,
            "password": "StrongPass123",
            "phone_no": "9999999999",
            "bank_name": "SBI",
            "aadhaar_no": "123456789012",
            "account_no": "1234567890",
        },
    )
    assert signup.status_code == 200, signup.text
    return email


def _login_and_capture_otp(client, monkeypatch, email):
    captured = {}

    def fake_send(recipient, otp):
        captured["email"] = recipient
        captured["otp"] = otp
        return True

    monkeypatch.setattr(service_module, "send_email_otp", fake_send)
    response = client.post(
        "/auth/login",
        json={"email": email, "password": "StrongPass123"},
    )
    assert response.status_code == 200, response.text
    assert captured.get("otp")
    return captured["otp"]


def test_otp_must_be_exactly_six_digits(client):
    _create_user(client)
    for invalid in ("12345", "1234567", "12a456", "１２３４５６", ""):
        response = client.post(
            "/auth/verify-otp",
            json={"email": "otp-user@example.com", "otp": invalid},
        )
        assert response.status_code == 422


def test_successful_otp_is_single_use(client, monkeypatch):
    email = _create_user(client)
    otp = _login_and_capture_otp(client, monkeypatch, email)

    first = client.post("/auth/verify-otp", json={"email": email, "otp": otp})
    assert first.status_code == 200, first.text
    assert first.json()["token"]

    replay = client.post("/auth/verify-otp", json={"email": email, "otp": otp})
    assert replay.status_code == 401


def test_five_wrong_attempts_invalidate_otp(client, monkeypatch):
    email = _create_user(client)
    otp = _login_and_capture_otp(client, monkeypatch, email)

    for attempt in range(4):
        response = client.post(
            "/auth/verify-otp",
            json={"email": email, "otp": "000000" if otp != "000000" else "999999"},
        )
        assert response.status_code == 401, response.text

    fifth = client.post(
        "/auth/verify-otp",
        json={"email": email, "otp": "000000" if otp != "000000" else "999999"},
    )
    assert fifth.status_code == 429

    correct_after_lockout = client.post(
        "/auth/verify-otp", json={"email": email, "otp": otp}
    )
    assert correct_after_lockout.status_code == 401


def test_missing_or_expired_otp_is_rejected(client, monkeypatch):
    email = _create_user(client)
    otp = _login_and_capture_otp(client, monkeypatch, email)
    delete_otp(email)

    response = client.post(
        "/auth/verify-otp", json={"email": email, "otp": otp}
    )
    assert response.status_code == 401


def test_email_delivery_failure_clears_otp_and_returns_503(client, monkeypatch):
    email = _create_user(client)
    monkeypatch.setattr(service_module, "send_email_otp", lambda *_: False)

    response = client.post(
        "/auth/login",
        json={"email": email, "password": "StrongPass123"},
    )
    assert response.status_code == 503
    assert "Unable to send" in response.json()["detail"]

    # Any generated challenge was removed when the email provider rejected it.
    assert redis_client.keys("auth:otp:*") == []


def test_otp_issuance_is_rate_limited_per_email(client, monkeypatch):
    email = _create_user(client)
    captured = {}

    def fake_send(recipient, otp):
        captured["otp"] = otp
        return True

    monkeypatch.setattr(service_module, "send_email_otp", fake_send)

    for _ in range(3):
        response = client.post(
            "/auth/login",
            json={"email": email, "password": "StrongPass123"},
        )
        assert response.status_code == 200, response.text

    limited = client.post(
        "/auth/login",
        json={"email": email, "password": "StrongPass123"},
    )
    assert limited.status_code == 429
    assert "Retry-After" in limited.headers


def test_redis_consumption_is_atomic_under_concurrent_verification():
    email = "race@example.com"
    otp = "482619"
    digest = _otp_digest(email, otp)
    store_otp(email, digest)

    def consume_once():
        return consume_otp(email, digest)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: consume_once(), range(2)))

    assert results.count(1) == 1
    assert results.count(0) == 1
