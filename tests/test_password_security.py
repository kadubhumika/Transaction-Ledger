import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend import core
from backend.bank_account_models import BankAccount
from backend.models import User
from backend.service import AuthService
from backend import service as service_module
from redis.exceptions import RedisError


@pytest.fixture(autouse=True)
def fast_bcrypt(monkeypatch):

    monkeypatch.setattr(core, "BCRYPT_ROUNDS", 4)

@pytest.fixture(autouse=True)
def fake_login_failure_store(monkeypatch):
    failures = {}

    def check(email, ip, *, limit):
        count = failures.get((email, ip), 0)
        return count < limit, 0 if count < limit else 900

    def record(email, ip, *, window_seconds):
        key = (email, ip)
        failures[key] = failures.get(key, 0) + 1
        return failures[key], window_seconds

    def clear(email, ip):
        failures.pop((email, ip), None)

    monkeypatch.setattr(service_module, "check_login_failures", check)
    monkeypatch.setattr(service_module, "record_login_failure", record)
    monkeypatch.setattr(service_module, "clear_login_failures", clear)

    return failures


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    User.__table__.create(engine)
    BankAccount.__table__.create(engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


@pytest.fixture
def sent(monkeypatch):
    box = {"emails": [], "otp": {}}

    def fake_send(email, otp):
        box["emails"].append((email, otp))
        return True

    def fake_store(email, otp_digest, ttl_seconds=300):
        box["otp"][email] = {
            "digest": otp_digest,
            "ttl": ttl_seconds,
        }

    monkeypatch.setattr(service_module, "send_email_otp", fake_send)
    monkeypatch.setattr(service_module, "store_otp", fake_store)

    return box


class Signup:  # stand-in for SignupData
    def __init__(self, **kw):
        self.name = "Asha"
        self.email = "asha@example.com"
        self.password = "Str0ngPass"
        self.phone_no = "9999999999"
        self.bank_name = "SBI"
        self.aadhaar_no = "123456789012"
        self.account_no = "1234567890"
        self.__dict__.update(kw)


class Login:
    def __init__(self, email, password):
        self.email, self.password = email, password


auth = AuthService()


def test_hash_is_bcrypt_not_the_plain_text():
    h = core.hash_password("Str0ngPass")
    assert h.startswith("$2b$")
    assert len(h) == 60
    assert "Str0ngPass" not in h
    assert not h.startswith("hashed_")


def test_same_password_gives_different_hashes_because_of_salt():
    assert core.hash_password("Str0ngPass") != core.hash_password("Str0ngPass")


def test_correct_password_verifies_and_wrong_one_does_not():
    h = core.hash_password("Str0ngPass")
    assert core.verify_password("Str0ngPass", h) is True
    assert core.verify_password("Str0ngPasS", h) is False
    assert core.verify_password("", h) is False


def test_long_passwords_are_fully_used_not_truncated_at_72_bytes():
    a = "A" * 100 + "x1"
    b = "A" * 100 + "y1"          # differs only AFTER byte 72
    h = core.hash_password(a)
    assert core.verify_password(a, h)
    assert not core.verify_password(b, h)


def test_unicode_password_works():
    pw = "pässwörd-密码-Aa1"
    assert core.verify_password(pw, core.hash_password(pw))


def test_garbage_or_missing_stored_hash_returns_false_instead_of_crashing():
    assert core.verify_password("x", None) is False
    assert core.verify_password("x", "") is False
    assert core.verify_password("x", "not-a-real-hash") is False
    assert core.verify_password("x", "$2b$12$tooshort") is False


def test_default_cost_factor_is_at_least_12(monkeypatch):
    monkeypatch.undo()                       # remove the fast_bcrypt override
    assert core.BCRYPT_ROUNDS >= 12


def test_password_length_limits():
    assert core.validate_password("Str0ngPass")
    assert not core.validate_password("Sh0rt")
    assert not core.validate_password("Aa1" + "x" * 130)   # > 128 chars

def test_legacy_hash_still_verifies_and_is_flagged_for_upgrade():
    legacy = "hashed_" + "Str0ngPass"
    assert core.is_legacy_hash(legacy)
    assert core.verify_password("Str0ngPass", legacy)
    assert not core.verify_password("wrong", legacy)
    assert core.needs_rehash(legacy)


def test_fresh_bcrypt_hash_does_not_need_rehash_but_weaker_cost_does(monkeypatch):
    h = core.hash_password("Str0ngPass")      # cost 4
    assert core.needs_rehash(h) is False
    monkeypatch.setattr(core, "BCRYPT_ROUNDS", 6)
    assert core.needs_rehash(h) is True        # cost 4 < 6


# --------------------------------------------------------------------- signup
def test_signup_stores_a_bcrypt_hash(db):
    assert auth.signup(Signup(), db) == {"message": "Signup successful"}
    user = db.query(User).filter_by(email="asha@example.com").one()
    assert user.password.startswith("$2b$")
    assert "Str0ngPass" not in user.password


def test_signup_rejects_weak_password_with_a_helpful_message(db):
    with pytest.raises(HTTPException) as exc:
        auth.signup(Signup(password="weak"), db)
    assert exc.value.status_code == 400
    assert "8-128 characters" in exc.value.detail
    assert db.query(User).count() == 0


# ---------------------------------------------------------------------- login
def test_login_with_correct_password_sends_an_otp(db, sent):
    auth.signup(Signup(), db)
    r = auth.login(Login("asha@example.com", "Str0ngPass"), db)
    assert r == {"message": "OTP sent"}
    assert len(sent["emails"]) == 1


def test_wrong_password_and_unknown_email_get_the_same_401(db, sent):
    auth.signup(Signup(), db)
    with pytest.raises(HTTPException) as wrong_pw:
        auth.login(Login("asha@example.com", "Wr0ngPassword"), db)
    with pytest.raises(HTTPException) as no_user:
        auth.login(Login("ghost@example.com", "Str0ngPass"), db)

    assert wrong_pw.value.status_code == no_user.value.status_code == 401
    assert wrong_pw.value.detail == no_user.value.detail == "Invalid email or password"
    assert sent["emails"] == []              # no OTP for either


def test_legacy_user_can_log_in_and_is_upgraded_to_bcrypt(db, sent):
    db.add(User(name="Old", email="old@example.com",
                password="hashed_" + "Str0ngPass",       # how the old code stored it
                phone_no="1", aadhaar_no="123456789012"))
    db.commit()

    r = auth.login(Login("old@example.com", "Str0ngPass"), db)
    assert r == {"message": "OTP sent"}

    stored = db.query(User).filter_by(email="old@example.com").one().password
    assert stored.startswith("$2b$")                      # upgraded in place
    # ...and the same password still works against the new hash
    assert auth.login(Login("old@example.com", "Str0ngPass"), db) == {"message": "OTP sent"}


def test_failed_legacy_login_does_not_change_the_stored_value(db, sent):
    db.add(User(name="Old", email="old@example.com", password="hashed_Str0ngPass",
                phone_no="1", aadhaar_no="123456789012"))
    db.commit()
    with pytest.raises(HTTPException):
        auth.login(Login("old@example.com", "Wr0ngPassword"), db)
    assert db.query(User).one().password == "hashed_Str0ngPass"

def test_failed_login_attempts_are_limited(db, sent):
    auth.signup(Signup(), db)

    ip = "192.0.2.10"

    for _ in range(9):
        with pytest.raises(HTTPException) as exc:
            auth.login(
                Login("asha@example.com", "WrongPassword"),
                db,
                client_ip=ip,
            )
        assert exc.value.status_code == 401

    with pytest.raises(HTTPException) as exc:
        auth.login(
            Login("asha@example.com", "WrongPassword"),
            db,
            client_ip=ip,
        )

    assert exc.value.status_code == 429
    assert "Retry-After" in exc.value.headers
    assert sent["emails"] == []


def test_successful_login_resets_failed_attempts(
    db, sent, fake_login_failure_store
):
    auth.signup(Signup(), db)
    ip = "192.0.2.20"

    for _ in range(3):
        with pytest.raises(HTTPException):
            auth.login(
                Login("asha@example.com", "WrongPassword"),
                db,
                client_ip=ip,
            )

    assert fake_login_failure_store[
        ("asha@example.com", ip)
    ] == 3

    result = auth.login(
        Login("asha@example.com", "Str0ngPass"),
        db,
        client_ip=ip,
    )

    assert result == {"message": "OTP sent"}
    assert ("asha@example.com", ip) not in fake_login_failure_store


def test_unknown_email_is_also_counted_for_login_failures(
    db, fake_login_failure_store
):
    ip = "192.0.2.30"

    for _ in range(10):
        with pytest.raises(HTTPException) as exc:
            auth.login(
                Login("ghost@example.com", "WrongPassword"),
                db,
                client_ip=ip,
            )

    assert exc.value.status_code == 429
    assert fake_login_failure_store[
        ("ghost@example.com", ip)
    ] == 10


def test_login_fails_closed_when_redis_is_unavailable(db, monkeypatch):
    def redis_unavailable(*args, **kwargs):
        raise RedisError("Redis unavailable")

    monkeypatch.setattr(
        service_module,
        "check_login_failures",
        redis_unavailable,
    )

    with pytest.raises(HTTPException) as exc:
        auth.login(
            Login("ghost@example.com", "WrongPassword"),
            db,
            client_ip="192.0.2.40",
        )

    assert exc.value.status_code == 503