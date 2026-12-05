"""Phase 3: atomic, race-safe transfers (needs PostgreSQL + Redis, see conftest.py)."""
import asyncio
import itertools
import random
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import httpx
import psycopg2
import pytest
from sqlalchemy import event, select, text
from sqlalchemy.exc import IntegrityError

from backend import core, scheduler_engine, transfer_core
from backend.bank_account_models import BankAccount
from backend.database import Base, SessionLocal, engine
from backend.fraud_service import FraudService
from backend.models import ScheduledPayment, User
from backend.profile_service import ProfileService
from backend.redis_client import redis_client
from backend.transaction_models import Transaction
from backend.transfer_core import (TransferError, execute_transfer,
                                   lock_accounts_in_order)
from main import app
from tests.db_helpers import build_schema

_ids = itertools.count(1)


# ---------------------------------------------------------------- fixtures
@pytest.fixture(scope="session", autouse=True)
def _tables():
    build_schema()          # real Alembic migrations, not create_all()


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    with engine.begin() as c:
        c.execute(text("TRUNCATE users, bank_accounts, transactions, "
                       "scheduled_payments RESTART IDENTITY CASCADE"))
    redis_client.flushdb()
    # Fraud has its own tests below; the storm tests would trip the 3-per-minute limit.
    monkeypatch.setattr(transfer_core.fraud, "enabled", False)


def make_user(email, balance=0):
    n = next(_ids)
    with SessionLocal() as db:
        db.add(User(name=email.split("@")[0], email=email, password="x",
                    phone_no="1", aadhaar_no=f"{n:012d}"))
        acct = BankAccount(user_email=email, bank_name="SBI",
                           account_no=f"{3000000000 + n}", balance=balance, is_active=True)
        db.add(acct)
        db.commit()
        return acct.id


def balance_of(email):
    with SessionLocal() as db:
        return db.scalar(select(BankAccount.balance).where(
            BankAccount.user_email == email, BankAccount.is_active == True))  # noqa: E712


def total_money():
    with SessionLocal() as db:
        return db.scalar(text("SELECT COALESCE(SUM(balance),0) FROM bank_accounts"))


def txn_count():
    with SessionLocal() as db:
        return db.scalar(text("SELECT count(*) FROM transactions"))


def transfer(sender, receiver, amount):
    """One transfer with its own session, like one web request."""
    db = SessionLocal()
    try:
        return "ok", execute_transfer(db, sender_email=sender, receiver_email=receiver,
                                      amount=amount, category="t", note="n")
    except TransferError as e:
        return "fail", e.payload
    finally:
        db.close()


def run_parallel(jobs, workers=64):
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(fn, *args) for fn, args in jobs]
        return [f.result() for f in futures]


# ===================================================== no overdraft / lost update
def test_150_parallel_transfers_drain_one_account_exactly():
    """A has 1000. 150 requests each try to send 10 at the same moment.
    Exactly 100 can succeed; A must end at exactly 0 and never dip below it."""
    make_user("a@x.com", 1000)
    make_user("b@x.com", 0)

    negative, stop = [], threading.Event()

    def watcher():
        while not stop.is_set():
            bal = balance_of("a@x.com")
            if bal < 0:
                negative.append(bal)
            time.sleep(0.001)

    t = threading.Thread(target=watcher)
    t.start()
    results = run_parallel([(transfer, ("a@x.com", "b@x.com", 10)) for _ in range(150)])
    stop.set()
    t.join()

    ok = [r for s, r in results if s == "ok"]
    failed = [r for s, r in results if s == "fail"]
    assert len(ok) == 100
    assert len(failed) == 50 and all(f["error"] == "Insufficient balance" for f in failed)
    assert balance_of("a@x.com") == 0
    assert balance_of("b@x.com") == 1000
    assert txn_count() == 100                     # one row per SUCCESSFUL transfer, no more
    assert not negative


def test_120_parallel_http_requests_never_overdraw():
    """Same property through the real HTTP stack (auth + FastAPI threadpool)."""
    make_user("a@x.com", 500)
    make_user("b@x.com", 0)
    headers = {"Authorization": f"Bearer {core.create_jwt('a@x.com')}"}
    body = {"receiver_email": "b@x.com", "amount": 10, "category": "t", "note": "n"}

    async def storm():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                     base_url="http://t") as c:
            return await asyncio.gather(*[c.post("/send-money", json=body, headers={**headers, "Idempotency-Key": str(uuid.uuid4())})
                                          for _ in range(120)])

    bodies = [r.json() for r in asyncio.run(storm())]
    assert sum(b.get("message") == "Transaction successful" for b in bodies) == 50
    assert sum(b.get("error") == "Insufficient balance" for b in bodies) == 70
    assert balance_of("a@x.com") == 0 and balance_of("b@x.com") == 500


def test_random_many_to_many_transfers_conserve_money():
    emails = [f"u{i}@x.com" for i in range(10)]
    for e in emails:
        make_user(e, 1000)
    rnd = random.Random(7)
    jobs = []
    for _ in range(400):
        s, r = rnd.sample(emails, 2)
        jobs.append((transfer, (s, r, rnd.randint(1, 400))))
    results = run_parallel(jobs)

    assert total_money() == 10_000                 # nothing created, nothing destroyed
    assert all(balance_of(e) >= 0 for e in emails)
    assert sum(s == "ok" for s, _ in results) > 100


def test_add_balance_does_not_overwrite_concurrent_transfers():
    """add-balance used to be `balance += amount` from a stale read, so it could
    wipe out a transfer committed in between. Mix 50 deposits with 50 withdrawals."""
    make_user("a@x.com", 1000)
    make_user("b@x.com", 0)

    def deposit():
        with SessionLocal() as db:
            return ProfileService().add_balance("a@x.com", 10, db)

    jobs = ([(deposit, ()) for _ in range(50)]
            + [(transfer, ("a@x.com", "b@x.com", 10)) for _ in range(50)])
    run_parallel(jobs)

    assert balance_of("a@x.com") == 1000 + 500 - 500
    assert balance_of("b@x.com") == 500


def test_add_balance_does_not_lose_a_transfer_that_commits_in_between():
    """Deterministic version: force the exact bad interleaving.
    add_balance READS the account; right after that read, a transfer from the
    same account commits in another session; then add_balance WRITES.
    With the old `balance += amount` the write used the stale balance and the
    transfer vanished (1000 + 10 instead of 1000 - 10 + 10)."""
    make_user("a@x.com", 1000)
    make_user("b@x.com", 0)
    fired = []

    @event.listens_for(engine, "after_cursor_execute")
    def interleave(conn, cursor, statement, params, context, executemany):
        if (not fired and statement.lstrip().startswith("SELECT")
                and "FROM bank_accounts" in statement and "user_email" in statement):
            fired.append(1)
            assert transfer("a@x.com", "b@x.com", 10)[0] == "ok"   # separate connection

    try:
        with SessionLocal() as db:
            ProfileService().add_balance("a@x.com", 10, db)
    finally:
        event.remove(engine, "after_cursor_execute", interleave)

    assert fired                                    # the interleaving really happened
    assert balance_of("b@x.com") == 10
    assert balance_of("a@x.com") == 1000            # 1000 - 10 (transfer) + 10 (deposit)


# ================================================================ deadlocks
def test_opposite_direction_transfers_do_not_deadlock():
    """A->B and B->A at the same time is the classic deadlock."""
    make_user("a@x.com", 10_000)
    make_user("b@x.com", 10_000)
    jobs = ([(transfer, ("a@x.com", "b@x.com", 7)) for _ in range(100)]
            + [(transfer, ("b@x.com", "a@x.com", 5)) for _ in range(100)])
    results = run_parallel(jobs)                   # a deadlock would raise here
    assert all(s == "ok" for s, _ in results)
    assert balance_of("a@x.com") == 10_000 - 700 + 500
    assert balance_of("b@x.com") == 10_000 + 700 - 500


def test_locks_are_taken_lowest_id_first():
    low = make_user("low@x.com")
    high = make_user("high@x.com")
    assert low < high
    seen = []

    @event.listens_for(engine, "before_cursor_execute")
    def spy(conn, cursor, statement, params, context, executemany):
        if "FOR UPDATE" in statement:
            seen.append(params["id_1"])

    db = SessionLocal()
    try:
        lock_accounts_in_order(db, [high, low])    # caller passes them "wrong"
        db.rollback()
    finally:
        event.remove(engine, "before_cursor_execute", spy)
        db.close()
    assert seen == [low, high]


def test_control_experiment_naive_lock_order_really_deadlocks():
    """Lock in the order the request names them and PostgreSQL kills one
    transaction with DeadlockDetected. This is what the ordering prevents, and it
    proves the tests above are able to fail."""
    a = make_user("a@x.com", 100)
    b = make_user("b@x.com", 100)
    dsn = engine.url.render_as_string(hide_password=False).replace("+psycopg2", "")
    barrier, errors = threading.Barrier(2), []

    def naive(first, second):
        conn = psycopg2.connect(dsn)
        try:
            cur = conn.cursor()
            cur.execute("SELECT id FROM bank_accounts WHERE id=%s FOR UPDATE", (first,))
            barrier.wait(timeout=10)
            cur.execute("SELECT id FROM bank_accounts WHERE id=%s FOR UPDATE", (second,))
            conn.commit()
        except psycopg2.errors.DeadlockDetected as e:
            errors.append(e)
            conn.rollback()
        finally:
            conn.close()

    t1 = threading.Thread(target=naive, args=(a, b))
    t2 = threading.Thread(target=naive, args=(b, a))
    t1.start(); t2.start(); t1.join(20); t2.join(20)
    assert len(errors) == 1


# ================================================================ all-or-nothing
def test_failure_after_balances_change_rolls_everything_back(monkeypatch):
    make_user("a@x.com", 100)
    make_user("b@x.com", 0)

    def explode(**kwargs):
        raise RuntimeError("power cut")

    # the balances are already changed in memory when the Transaction row is built
    monkeypatch.setattr(transfer_core, "Transaction", explode)
    db = SessionLocal()
    with pytest.raises(RuntimeError):
        execute_transfer(db, sender_email="a@x.com", receiver_email="b@x.com",
                         amount=60, category="t", note="n")
    db.close()
    assert balance_of("a@x.com") == 100 and balance_of("b@x.com") == 0
    assert txn_count() == 0


@pytest.mark.parametrize("amount,error", [(0, "positive"), (-5, "positive")])
def test_non_positive_amounts_fail_in_the_core_too(amount, error):
    make_user("a@x.com", 100); make_user("b@x.com", 100)
    status, payload = transfer("a@x.com", "b@x.com", amount)
    assert status == "fail" and error in payload["error"]
    assert balance_of("a@x.com") == 100 and balance_of("b@x.com") == 100


def test_unknown_accounts_and_self_transfer_are_rejected():
    make_user("a@x.com", 100)
    assert transfer("a@x.com", "ghost@x.com", 5)[1]["error"] == "receiver account not found"
    assert transfer("ghost@x.com", "a@x.com", 5)[1]["error"] == "sender account not found"
    assert transfer("a@x.com", "a@x.com", 5)[1]["error"] == "Cannot transfer to the same account"


def test_database_itself_refuses_a_negative_balance():
    make_user("a@x.com", 100)
    with SessionLocal() as db:
        with pytest.raises(IntegrityError) as e:
            db.execute(text("UPDATE bank_accounts SET balance = -1 WHERE user_email='a@x.com'"))
            db.commit()
        assert "ck_balance_non_negative" in str(e.value)


def test_idempotency_key_replays_same_transfer_without_moving_money_twice():
    make_user("a@x.com", 500)
    make_user("b@x.com", 0)
    headers = {
        "Authorization": f"Bearer {core.create_jwt('a@x.com')}",
        "Idempotency-Key": "same-transfer-request-0001",
    }
    body = {"receiver_email": "b@x.com", "amount": 100, "category": "t", "note": "n"}

    async def go():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            first = await c.post("/send-money", json=body, headers=headers)
            second = await c.post("/send-money", json=body, headers=headers)
            return first.json(), second.json()

    first, second = asyncio.run(go())
    assert first["message"] == "Transaction successful"
    assert second["message"] == "Transaction already processed"
    assert first["transaction_id"] == second["transaction_id"]
    assert balance_of("a@x.com") == 400 and balance_of("b@x.com") == 100
    assert txn_count() == 1


def test_idempotency_key_cannot_be_reused_for_different_payload():
    make_user("a@x.com", 500)
    make_user("b@x.com", 0)
    make_user("c@x.com", 0)
    headers = {
        "Authorization": f"Bearer {core.create_jwt('a@x.com')}",
        "Idempotency-Key": "same-transfer-request-0002",
    }

    async def go():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            await c.post("/send-money", json={"receiver_email": "b@x.com", "amount": 100, "category": "t", "note": "n"}, headers=headers)
            return await c.post("/send-money", json={"receiver_email": "c@x.com", "amount": 100, "category": "t", "note": "n"}, headers=headers)

    response = asyncio.run(go())
    assert response.json()["status_code"] == 409
    assert balance_of("a@x.com") == 400
    assert balance_of("b@x.com") == 100 and balance_of("c@x.com") == 0
    assert txn_count() == 1


def test_frozen_account_cannot_send_or_receive():
    make_user("a@x.com", 500)
    make_user("b@x.com", 0)
    with SessionLocal() as db:
        db.query(BankAccount).filter(BankAccount.user_email == "a@x.com").update({"account_status": "FROZEN"})
        db.commit()
    status, result = transfer("a@x.com", "b@x.com", 10)
    assert status == "fail" and "frozen" in result["error"]
    assert balance_of("a@x.com") == 500


def test_daily_transfer_limit_is_enforced(monkeypatch):
    from decimal import Decimal
    from backend.config import settings
    monkeypatch.setattr(settings, "DAILY_TRANSFER_LIMIT", Decimal("50.00"))
    make_user("a@x.com", 500)
    make_user("b@x.com", 0)
    assert transfer("a@x.com", "b@x.com", 40)[0] == "ok"
    status, result = transfer("a@x.com", "b@x.com", 20)
    assert status == "fail" and result["error"] == "Daily transfer limit exceeded"
    assert balance_of("a@x.com") == 460 and balance_of("b@x.com") == 40


def test_cache_failure_after_commit_does_not_become_an_error(monkeypatch):
    import backend.transaction_service as ts
    make_user("a@x.com", 1000); make_user("b@x.com", 0)
    monkeypatch.setattr(ts.cache, "save_balance",
                        lambda *a, **k: (_ for _ in ()).throw(ConnectionError("redis down")))
    headers = {"Authorization": f"Bearer {core.create_jwt('a@x.com')}"}
    body = {"receiver_email": "b@x.com", "amount": 100, "category": "t", "note": "n"}

    async def go():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                     base_url="http://t") as c:
            return await c.post("/send-money", json=body, headers={**headers, "Idempotency-Key": str(uuid.uuid4())})

    r = asyncio.run(go())
    assert r.status_code == 200 and r.json()["message"] == "Transaction successful"
    assert balance_of("a@x.com") == 900


# ====================================================================== fraud
def test_fraud_velocity_counter_is_atomic_under_concurrency():
    f = FraudService(); f.enabled = True
    a, b = BankAccount(user_email="a@x", balance=10_000), BankAccount(user_email="b@x")
    run_parallel([(f.calculate_risk, (a, b, 10)) for _ in range(50)], workers=25)
    assert int(redis_client.get("txn_count:a@x")) == 50        # no lost increments
    assert 0 < redis_client.ttl("txn_count:a@x") <= 60         # and it always expires


def test_fraud_scores_and_blocking(monkeypatch):
    f = FraudService(); f.enabled = True
    a, b = BankAccount(user_email="a@x", balance=10_000), BankAccount(user_email="b@x")
    assert [f.calculate_risk(a, b, 10) for _ in range(5)] == [20, 0, 0, 40, 40]

    make_user("c@x.com", 1000); make_user("d@x.com", 0)
    monkeypatch.setattr(transfer_core.fraud, "enabled", True)
    monkeypatch.setattr(transfer_core.fraud, "VELOCITY_LIMIT", 0)   # 40 + 20 + 30 = 90
    status, payload = transfer("c@x.com", "d@x.com", 900)
    assert status == "fail" and payload["status"] == "blocked" and payload["risk_score"] >= 70
    assert balance_of("c@x.com") == 1000 and txn_count() == 0


def test_an_impossible_transfer_does_not_touch_the_fraud_counters(monkeypatch):
    make_user("a@x.com", 10); make_user("b@x.com", 0)
    monkeypatch.setattr(transfer_core.fraud, "enabled", True)
    assert transfer("a@x.com", "b@x.com", 500)[1]["error"] == "Insufficient balance"
    assert redis_client.get("txn_count:a@x.com") is None


# ================================================================== scheduler
def schedule(amount=100, delta=timedelta(minutes=-1), sender="a@x.com"):
    with SessionLocal() as db:
        p = ScheduledPayment(sender_email=sender, receiver_email="b@x.com", amount=amount,
                             category="rent", note="n", status="pending",
                             scheduled_time=datetime.utcnow() + delta)
        db.add(p); db.commit()
        return p.id


def payment_status(pid):
    with SessionLocal() as db:
        return db.get(ScheduledPayment, pid).status


def test_due_payment_runs_once_across_repeated_ticks():
    make_user("a@x.com", 1000); make_user("b@x.com", 0)
    pid = schedule()
    scheduler_engine.execute_scheduled_payments()
    scheduler_engine.execute_scheduled_payments()
    assert payment_status(pid) == "completed"
    assert balance_of("b@x.com") == 100 and txn_count() == 1


def test_twelve_racing_workers_post_the_payment_exactly_once():
    make_user("a@x.com", 1000); make_user("b@x.com", 0)
    pid = schedule()
    results = run_parallel([(scheduler_engine._run_one, (pid,)) for _ in range(12)], workers=12)
    assert results.count("completed") == 1
    assert set(results) <= {"completed", "skipped"}
    assert balance_of("b@x.com") == 100 and txn_count() == 1


def test_scheduler_uses_utc_not_server_local_time(monkeypatch):
    """Regression: on an IST machine a payment due in 1 hour ran immediately,
    because stored UTC times were compared with local now()."""
    class ServerInIST(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.utcnow() + timedelta(hours=5, minutes=30)

    monkeypatch.setattr(scheduler_engine, "datetime", ServerInIST)
    make_user("a@x.com", 1000); make_user("b@x.com", 0)
    later = schedule(delta=timedelta(hours=1))
    due = schedule(delta=timedelta(minutes=-1))
    scheduler_engine.execute_scheduled_payments()
    assert payment_status(later) == "pending"          # not early
    assert payment_status(due) == "completed"


def test_scheduled_payment_with_too_little_money_fails_and_moves_nothing():
    make_user("a@x.com", 10); make_user("b@x.com", 0)
    pid = schedule(amount=500)
    scheduler_engine.execute_scheduled_payments()
    assert payment_status(pid) == "failed"
    assert balance_of("a@x.com") == 10 and txn_count() == 0


def test_one_bad_payment_does_not_stop_the_others():
    make_user("a@x.com", 1000); make_user("b@x.com", 0)
    bad = schedule(amount=5000)                        # will fail
    good = schedule(amount=100)
    scheduler_engine.execute_scheduled_payments()
    assert payment_status(bad) == "failed" and payment_status(good) == "completed"
    assert balance_of("b@x.com") == 100
