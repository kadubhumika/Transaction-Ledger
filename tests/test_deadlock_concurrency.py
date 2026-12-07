
"""Tier 3 Phase 4: concurrent transfer reliability tests."""

import itertools
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import select, text

from backend.bank_account_models import BankAccount
from backend.database import SessionLocal, engine
from backend.models import User
from backend.transfer_core import TransferError, execute_transfer
from tests.db_helpers import build_schema

_ids = itertools.count(10000)


@pytest.fixture(scope="module", autouse=True)
def setup_schema():
    build_schema()



@pytest.fixture(autouse=True)
def clean_database(monkeypatch):
    with engine.begin() as conn:
        conn.execute(text(
            "TRUNCATE users, bank_accounts, transactions, "
            "scheduled_payments, journal_entries, journal_batches, "
            "ledger_accounts RESTART IDENTITY CASCADE"
        ))

    import backend.transfer_core as transfer_core
    monkeypatch.setattr(transfer_core.fraud, "enabled", False)


def make_user(email, balance):
    n = next(_ids)
    with SessionLocal() as db:
        db.add(User(
            name=email.split("@")[0],
            email=email,
            password="x",
            phone_no="1",
            aadhaar_no=f"{n:012d}",
        ))
        account = BankAccount(
            user_email=email,
            bank_name="SBI",
            account_no=str(5000000000 + n),
            balance=balance,
            is_active=True,
        )
        db.add(account)
        db.commit()
        return account.id


def balance_of(email):
    with SessionLocal() as db:
        return db.scalar(
            select(BankAccount.balance).where(
                BankAccount.user_email == email,
                BankAccount.is_active.is_(True),
            )
        )


def transfer(sender, receiver, amount):
    with SessionLocal() as db:
        try:
            execute_transfer(
                db,
                sender_email=sender,
                receiver_email=receiver,
                amount=amount,
                category="concurrency-test",
                note="reliability test",
                check_fraud=False,
            )
            return "success"
        except TransferError as exc:
            return exc.payload
        except Exception:
            # Unexpected database/deadlock errors must fail the test.
            raise


def total_money():
    with SessionLocal() as db:
        return db.scalar(text(
            "SELECT COALESCE(SUM(balance), 0) FROM bank_accounts"
        ))


def test_concurrent_opposite_direction_transfers_preserve_balances():
    make_user("alice@test.com", 10000)
    make_user("bob@test.com", 10000)

    jobs = (
        [("alice@test.com", "bob@test.com", 7) for _ in range(100)]
        + [("bob@test.com", "alice@test.com", 5) for _ in range(100)]
    )

    with ThreadPoolExecutor(max_workers=32) as pool:
        results = list(pool.map(lambda args: transfer(*args), jobs))

    assert results.count("success") == 200
    assert balance_of("alice@test.com") == 9800
    assert balance_of("bob@test.com") == 10200
    assert total_money() == 20000


def test_many_accounts_concurrent_transfers_conserve_total_money():
    emails = [f"user{i}@test.com" for i in range(8)]

    for email in emails:
        make_user(email, 1000)

    jobs = []
    for i in range(200):
        sender = emails[i % len(emails)]
        receiver = emails[(i + 1) % len(emails)]
        jobs.append((sender, receiver, 10))

    with ThreadPoolExecutor(max_workers=32) as pool:
        results = list(pool.map(lambda args: transfer(*args), jobs))

    assert results.count("success") == 200
    assert total_money() == 8000
    assert all(balance_of(email) >= 0 for email in emails)
