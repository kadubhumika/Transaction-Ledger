"""Phase 2: JWT + ownership (authorization) tests."""
import json
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from starlette.websockets import WebSocketDisconnect

from backend import core
from backend import service as service_module
from backend.database import Base, SessionLocal, engine
from backend.redis_client import redis_client
from main import app
from tests.db_helpers import build_schema
import time

from backend.websocket_pubsub import (
    WEBSOCKET_NOTIFICATION_CHANNEL,
    publish_notification,
)
ROOT = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------- fixtures
@pytest.fixture(scope="session", autouse=True)
def _tables():
    build_schema()          # real Alembic migrations, not create_all()


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    monkeypatch.setattr(core, "BCRYPT_ROUNDS", 4)          # fast hashing in tests
    with engine.begin() as c:
        c.execute(text("TRUNCATE users, bank_accounts, transactions, "
                       "scheduled_payments RESTART IDENTITY CASCADE"))
    redis_client.flushdb()


@pytest.fixture
def client():
    return TestClient(app)          # no `with`: startup (scheduler) is not run


_counter = {"n": 0}


def register(client, monkeypatch, name, funds=0):
    """Real signup -> login -> OTP -> token flow. Returns a small user object."""
    _counter["n"] += 1
    n = _counter["n"]
    email = f"{name}@example.com"
    password = "Str0ngPass"

    r = client.post("/auth/signup", json={
        "name": name, "email": email, "password": password,
        "phone_no": "9999999999", "bank_name": "SBI",
        "aadhaar_no": f"{n:012d}", "account_no": f"{1000000000 + n}"})
    assert r.json() == {"message": "Signup successful"}, r.text

    sent = {}

    def fake_send_email(recipient, otp):
        sent["otp"] = otp
        return True

    monkeypatch.setattr(service_module, "send_email_otp", fake_send_email)
    assert client.post("/auth/login", json={"email": email, "password": password}).status_code == 200
    r = client.post("/auth/verify-otp", json={"email": email, "otp": sent["otp"]})
    assert r.status_code == 200, r.text
    token = r.json()["token"]

    user = type("U", (), {})()
    user.email, user.token, user.account_no = email, token, f"{1000000000 + n}"
    user.h = {"Authorization": f"Bearer {token}"}
    if funds:
        assert client.post("/add-balance", json={"amount": funds}, headers=user.h).status_code == 200
    return user


def balance(user, client):
    return client.get(f"/profile/{user.email}", headers=user.h).json()["balance"]


# ================================================================== JWT itself
def test_token_has_subject_issue_and_expiry():
    payload = core.decode_jwt(core.create_jwt("a@example.com"))
    assert payload["sub"] == "a@example.com"
    assert payload["exp"] - payload["iat"] == core.ACCESS_TOKEN_EXPIRE_MINUTES * 60


def _forge(secret=core.SECRET_KEY, alg="HS256", **over):
    now = datetime.now(timezone.utc)
    claims = {"sub": "a@example.com", "iat": now, "exp": now + timedelta(minutes=5)}
    claims.update(over)
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, secret, algorithm=alg)


@pytest.mark.parametrize("token", [
    _forge(exp=datetime.now(timezone.utc) - timedelta(seconds=5)),   # expired
    _forge(secret="some-other-secret-that-is-long-enough-123456"),     # wrong signature
    _forge(secret="", alg="none"),                                     # alg=none attack
    _forge(exp=None),                                                  # no expiry
    jwt.encode({"email": "a@example.com"}, core.SECRET_KEY, "HS256"),  # OLD token format
    "not.a.jwt",
])
def test_bad_tokens_are_rejected(token):
    with pytest.raises(jwt.PyJWTError):
        core.decode_jwt(token)


@pytest.mark.parametrize("env", [{}, {"SECRET_KEY": "mysecret"}])
def test_app_refuses_to_start_without_a_strong_secret(env):
    import os
    clean_env = {k: v for k, v in os.environ.items() if k != "SECRET_KEY"}
    clean_env.update(env, PYTHONPATH=str(ROOT),
                     ENV_FILE="no-such-file.env")      # a real .env must not supply the key
    r = subprocess.run([sys.executable, "-c", "import backend.core"],
                       env=clean_env, cwd=ROOT, capture_output=True, text=True)
    assert r.returncode != 0
    assert "SECRET_KEY" in r.stderr


# ====================================================== 401: no / bad token
PROTECTED = [
    ("GET", "/auth/me", None),
    ("POST", "/send-money", {"receiver_email": "b@example.com", "amount": 5, "category": "c", "note": "n"}),
    ("GET", "/history/a@example.com", None),
    ("GET", "/profile/a@example.com", None),
    ("PUT", "/profile/a@example.com", {"name": "x", "phone_no": "1", "bank_name": "b"}),
    ("POST", "/add-balance", {"amount": 5}),
    ("GET", "/analytics/a@example.com", None),
    ("GET", "/download-statement/a@example.com", None),
    ("POST", "/schedule-payment", {"receiver_email": "b@example.com", "amount": 5, "category": "c",
                                   "note": "n", "scheduled_date": "2030-01-01", "scheduled_time": "10:00"}),
    ("GET", "/search/a", None),
    ("POST", "/accounts/create", {"bank_name": "SBI", "account_no": "1234567890"}),
    ("GET", "/accounts/a@example.com", None),
    ("POST", "/accounts/switch", {"account_no": "1234567890"}),
    ("GET", "/accounts/active/a@example.com", None),
    ("GET", "/accounts/summary/a@example.com", None),
]


@pytest.mark.parametrize("method,path,body", PROTECTED)
def test_every_protected_route_requires_a_token(client, method, path, body):
    r = client.request(method, path, json=body)
    assert r.status_code == 401
    assert r.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize("auth", ["Bearer garbage", "Bearer ", "Basic abc", "abc"])
def test_garbage_authorization_header_is_401(client, auth):
    assert client.get("/auth/me", headers={"Authorization": auth}).status_code == 401


def test_expired_token_gets_a_clear_message(client):
    old = _forge(exp=datetime.now(timezone.utc) - timedelta(seconds=5))
    r = client.get("/auth/me", headers={"Authorization": f"Bearer {old}"})
    assert r.status_code == 401 and "expired" in r.json()["detail"]


def test_token_of_a_deleted_user_stops_working(client, monkeypatch):
    a = register(client, monkeypatch, "alice")
    assert client.get("/auth/me", headers=a.h).status_code == 200
    with engine.begin() as c:
        c.execute(text("DELETE FROM users WHERE email = :e"), {"e": a.email})
    assert client.get("/auth/me", headers=a.h).status_code == 401


def test_public_routes_stay_public(client):
    assert client.post("/auth/login", json={"email": "x@example.com", "password": "Whatever1"}).status_code == 401
    assert client.get("/auth/me").status_code == 401


# =========================================================== 403: IDOR / ownership
OWNED = [
    ("GET", "/profile/{b}", None),
    ("PUT", "/profile/{b}", {"name": "pwned", "phone_no": "0", "bank_name": "x"}),
    ("GET", "/history/{b}", None),
    ("GET", "/analytics/{b}", None),
    ("GET", "/accounts/{b}", None),
    ("GET", "/accounts/active/{b}", None),
    ("GET", "/accounts/summary/{b}", None),
    ("GET", "/download-statement/{b}", None),
]


@pytest.mark.parametrize("method,path,body", OWNED)
def test_you_cannot_touch_another_users_data(client, monkeypatch, method, path, body):
    alice = register(client, monkeypatch, "alice")
    bob = register(client, monkeypatch, "bob", funds=500)
    r = client.request(method, path.format(b=bob.email), json=body, headers=alice.h)
    assert r.status_code == 403
    assert "bob" not in r.text                       # nothing about Bob leaks
    # and Bob's data is untouched
    assert client.get(f"/profile/{bob.email}", headers=bob.h).json()["name"] == "bob"


def test_you_can_access_your_own_data(client, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)                      # the PDF is written to cwd
    a = register(client, monkeypatch, "alice", funds=250)
    e = a.email
    assert client.get("/auth/me", headers=a.h).json()["email"] == e
    assert client.get(f"/profile/{e}", headers=a.h).json()["balance"] == 250
    assert client.get(f"/history/{e}", headers=a.h).status_code == 200
    assert client.get(f"/analytics/{e}", headers=a.h).status_code == 200
    assert client.get(f"/accounts/{e}", headers=a.h).json()[0]["balance"] == 250
    assert client.get(f"/accounts/active/{e}", headers=a.h).json()["balance"] == 250
    assert client.get(f"/accounts/summary/{e}", headers=a.h).json()["total_balance"] == 250
    r = client.get(f"/download-statement/{e}", headers=a.h)
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    assert client.put(f"/profile/{e}", headers=a.h, json={
        "name": "Alice B", "phone_no": "1", "bank_name": "SBI"}).status_code == 200
    assert client.get(f"/profile/{e}", headers=a.h).json()["name"] == "Alice B"


def test_email_comparison_ignores_case(client, monkeypatch):
    a = register(client, monkeypatch, "alice")
    assert client.get(f"/profile/{a.email.upper()}", headers=a.h).status_code == 200


# ============================================================ send-money
def send(client, user, to, amount, **extra):
    import uuid
    body = {"receiver_email": to.email, "amount": amount, "category": "c", "note": "n", **extra}
    return client.post("/send-money", json=body, headers={**user.h, "Idempotency-Key": str(uuid.uuid4())})


def test_transfer_uses_the_token_identity(client, monkeypatch):
    a = register(client, monkeypatch, "alice", funds=1000)
    b = register(client, monkeypatch, "bob")
    r = send(client, a, b, 100)
    assert r.json()["message"] == "Transaction successful", r.text
    assert balance(a, client) == 900 and balance(b, client) == 100


def test_cannot_spend_from_someone_elses_account_by_naming_them(client, monkeypatch):
    a = register(client, monkeypatch, "alice")
    b = register(client, monkeypatch, "bob", funds=1000)
    c = register(client, monkeypatch, "carol")
    # Alice (attacker) tries: "sender_email = bob, receiver = carol"
    r = send(client, a, c, 500, sender_email=b.email)
    assert r.status_code == 403
    assert balance(b, client) == 1000 and balance(c, client) == 0


@pytest.mark.parametrize("amount", [0, -1, -500])
def test_non_positive_amounts_are_rejected(client, monkeypatch, amount):
    a = register(client, monkeypatch, "alice", funds=100)
    b = register(client, monkeypatch, "bob", funds=100)
    r = send(client, a, b, amount)
    assert r.status_code == 422
    assert balance(a, client) == 100 and balance(b, client) == 100   # nothing moved


def test_cannot_send_to_yourself(client, monkeypatch):
    a = register(client, monkeypatch, "alice", funds=100)
    assert send(client, a, a, 10).status_code == 400


# ========================================================== money creation
def test_add_balance_credits_only_the_callers_account(client, monkeypatch):
    a = register(client, monkeypatch, "alice")
    b = register(client, monkeypatch, "bob")
    assert client.post("/add-balance", json={"email": b.email, "amount": 50}, headers=a.h).status_code == 403
    assert balance(b, client) == 0
    assert client.post("/add-balance", json={"amount": 50}, headers=a.h).json()["updated_balance"] == 50


@pytest.mark.parametrize("amount", [0, -100, 100_001, 10**12])
def test_add_balance_rejects_negative_zero_and_huge_amounts(client, monkeypatch, amount):
    a = register(client, monkeypatch, "alice", funds=10)
    assert client.post("/add-balance", json={"amount": amount}, headers=a.h).status_code == 400
    assert balance(a, client) == 10


def test_create_account_ignores_a_client_supplied_balance_and_email(client, monkeypatch):
    a = register(client, monkeypatch, "alice")
    b = register(client, monkeypatch, "bob")
    r = client.post("/accounts/create", headers=a.h, json={
        "email": b.email,                       # attacker names someone else
        "bank_name": "HDFC", "account_no": "5555555555",
        "balance": 9_999_999})                  # and asks for free money
    assert r.status_code == 200
    mine = client.get(f"/accounts/{a.email}", headers=a.h).json()
    assert [x["account_no"] for x in mine if x["account_no"] == "5555555555"] == ["5555555555"]
    assert all(x["balance"] == 0 for x in mine if x["account_no"] == "5555555555")
    assert len(client.get(f"/accounts/{b.email}", headers=b.h).json()) == 1   # Bob got nothing


def test_create_account_validates_input_and_duplicates(client, monkeypatch):
    a = register(client, monkeypatch, "alice")
    assert client.post("/accounts/create", headers=a.h,
                       json={"bank_name": "SBI", "account_no": "123"}).status_code == 400
    assert client.post("/accounts/create", headers=a.h,
                       json={"bank_name": "  ", "account_no": "1234567890"}).status_code == 400
    dup = client.post("/accounts/create", headers=a.h,
                      json={"bank_name": "SBI", "account_no": a.account_no})
    assert dup.status_code == 400 and "already exists" in dup.json()["detail"]


def test_cannot_switch_to_someone_elses_account(client, monkeypatch):
    a = register(client, monkeypatch, "alice")
    b = register(client, monkeypatch, "bob")
    r = client.post("/accounts/switch", headers=a.h, json={"account_no": b.account_no})
    assert r.json() == {"error": "Account not found"}
    active = client.get(f"/accounts/active/{a.email}", headers=a.h).json()
    assert active["account_no"] == a.account_no          # Alice's own account still active
    # and Bob's account is not deactivated either
    assert client.get(f"/accounts/active/{b.email}", headers=b.h).json()["account_no"] == b.account_no


def test_switching_between_your_own_accounts_works(client, monkeypatch):
    a = register(client, monkeypatch, "alice")
    client.post("/accounts/create", headers=a.h, json={"bank_name": "HDFC", "account_no": "7777777777"})
    r = client.post("/accounts/switch", headers=a.h, json={"account_no": "7777777777"})
    assert r.json() == {"message": "Active account switched"}
    assert client.get(f"/accounts/active/{a.email}", headers=a.h).json()["account_no"] == "7777777777"


# ============================================================ scheduled
SCHED = {"category": "rent", "note": "n", "scheduled_date": "2030-01-01", "scheduled_time": "10:00"}


def test_schedule_payment_uses_token_identity(client, monkeypatch):
    a = register(client, monkeypatch, "alice")
    b = register(client, monkeypatch, "bob")
    r = client.post("/schedule-payment", headers=a.h,
                    json={"receiver_email": b.email, "amount": 10, **SCHED})
    assert r.json() == {"message": "Payment Scheduled Successfully"}
    with engine.begin() as c:
        row = c.execute(text("SELECT sender_email FROM scheduled_payments")).one()
    assert row[0] == a.email


def test_cannot_schedule_payments_from_someone_else(client, monkeypatch):
    a = register(client, monkeypatch, "alice")
    b = register(client, monkeypatch, "bob", funds=100)
    c = register(client, monkeypatch, "carol")
    r = client.post("/schedule-payment", headers=a.h,
                    json={"sender_email": b.email, "receiver_email": c.email, "amount": 10, **SCHED})
    assert r.status_code == 403
    with engine.begin() as conn:
        assert conn.execute(text("SELECT count(*) FROM scheduled_payments")).scalar() == 0


@pytest.mark.parametrize("amount", [0, -50])
def test_cannot_schedule_non_positive_amounts(client, monkeypatch, amount):
    a = register(client, monkeypatch, "alice")
    b = register(client, monkeypatch, "bob")
    r = client.post("/schedule-payment", headers=a.h,
                    json={"receiver_email": b.email, "amount": amount, **SCHED})
    assert r.status_code == 422


# ================================================================ search
def test_search_hides_other_peoples_money_details(client, monkeypatch):
    a = register(client, monkeypatch, "alice")
    register(client, monkeypatch, "bobby", funds=777)
    users = client.get("/search/bobby", headers=a.h).json()["users"]
    assert [u["email"] for u in users] == ["bobby@example.com"]
    assert set(users[0]) == {"name", "email", "bank_name"}      # no balance, no account_no
    assert "777" not in json.dumps(users)


def test_old_cached_search_results_with_balances_are_never_served(client, monkeypatch):
    a = register(client, monkeypatch, "alice")
    redis_client.set("search:bobby", json.dumps([{"name": "x", "email": "x", "balance": 999,
                                                  "account_no": "1111111111", "bank_name": "SBI"}]))
    body = client.get("/search/bobby", headers=a.h).text
    assert "999" not in body and "account_no" not in body


# ============================================================ WebSocket
def ws_auth(ws, token):
    ws.send_text(json.dumps({"type": "auth", "token": token}))


def test_websocket_accepts_a_valid_token(client, monkeypatch):
    a = register(client, monkeypatch, "alice")
    with client.websocket_connect("/ws") as ws:
        ws_auth(ws, a.token)
        assert json.loads(ws.receive_text()) == {"type": "auth_ok"}


@pytest.mark.parametrize("first_message", [
    "not json", json.dumps({"type": "auth", "token": "garbage"}),
    json.dumps({"type": "hello"}), json.dumps({"type": "auth", "token": 123})])
def test_websocket_rejects_bad_first_messages(client, first_message):
    with client.websocket_connect("/ws") as ws:
        ws.send_text(first_message)
        with pytest.raises(WebSocketDisconnect) as e:
            ws.receive_text()
        assert e.value.code == 4401


def test_websocket_closes_if_no_auth_arrives_in_time(client, monkeypatch):
    import main
    monkeypatch.setattr(main, "WS_AUTH_TIMEOUT_SECONDS", 0.3)
    with client.websocket_connect("/ws") as ws:
        with pytest.raises(WebSocketDisconnect) as e:
            ws.receive_text()
        assert e.value.code == 4401


def test_old_unauthenticated_ws_route_is_gone(client):
    with pytest.raises(Exception):
        with client.websocket_connect("/ws/victim@example.com"):
            pass


def test_you_only_get_your_own_notifications(monkeypatch):
    import time

    from backend.redis_client import redis_client
    from backend.websocket_pubsub import WEBSOCKET_NOTIFICATION_CHANNEL

    with TestClient(app) as live_client:
        a = register(live_client, monkeypatch, "alice", funds=1000)
        b = register(live_client, monkeypatch, "bob")
        c = register(live_client, monkeypatch, "carol")

        # Wait until this worker subscribes to Redis.
        deadline = time.monotonic() + 5

        while time.monotonic() < deadline:
            subscribers = dict(
                redis_client.pubsub_numsub(
                    WEBSOCKET_NOTIFICATION_CHANNEL
                )
            )

            if subscribers.get(WEBSOCKET_NOTIFICATION_CHANNEL, 0) > 0:
                break

            time.sleep(0.05)
        else:
            pytest.fail("Redis WebSocket subscriber did not start")

        with live_client.websocket_connect("/ws") as wb:
            ws_auth(wb, b.token)
            assert json.loads(wb.receive_text())["type"] == "auth_ok"

            response = send(live_client, a, b, 25)
            assert response.json()["message"] == "Transaction successful"

            assert "25 received from alice@example.com" in wb.receive_text()

        with live_client.websocket_connect("/ws") as wc:
            ws_auth(wc, c.token)
            assert json.loads(wc.receive_text())["type"] == "auth_ok"


# ================================================================== CORS
def test_cors_only_allows_the_real_frontend(client):
    good = "https://transaction-ledger-frontend.onrender.com"
    r = client.options("/send-money", headers={
        "Origin": good, "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "authorization,content-type"})
    assert r.headers.get("access-control-allow-origin") == good
    assert "access-control-allow-credentials" not in r.headers

    r = client.options("/send-money", headers={
        "Origin": "https://evil.example", "Access-Control-Request-Method": "POST"})
    assert "access-control-allow-origin" not in r.headers

def test_redis_pubsub_delivers_to_multiple_websocket_connections(
    monkeypatch,
):
    with TestClient(app) as live_client:
        user = register(live_client, monkeypatch, "multi")

        with (
            live_client.websocket_connect("/ws") as ws1,
            live_client.websocket_connect("/ws") as ws2,
        ):
            ws_auth(ws1, user.token)
            assert json.loads(ws1.receive_text())["type"] == "auth_ok"

            ws_auth(ws2, user.token)
            assert json.loads(ws2.receive_text())["type"] == "auth_ok"

            # Wait until this app worker subscribes to Redis.
            deadline = time.monotonic() + 5

            while time.monotonic() < deadline:
                subscribers = dict(
                    redis_client.pubsub_numsub(
                        WEBSOCKET_NOTIFICATION_CHANNEL
                    )
                )
                if subscribers.get(
                    WEBSOCKET_NOTIFICATION_CHANNEL, 0
                ) > 0:
                    break
                time.sleep(0.05)
            else:
                pytest.fail("WebSocket Redis subscriber did not start")

            publish_notification(
                user.email,
                "Pub/Sub notification test",
            )

            assert ws1.receive_text() == "Pub/Sub notification test"
            assert ws2.receive_text() == "Pub/Sub notification test"
