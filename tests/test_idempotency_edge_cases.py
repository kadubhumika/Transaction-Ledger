
"""Tier 3 Phase 4: idempotency edge-case tests."""

import asyncio
import itertools
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from sqlalchemy import text

from backend import core
from backend.bank_account_models import BankAccount
from backend.database import SessionLocal, engine
from backend.ledger_models import JournalBatch, JournalEntry
from backend.models import User
from backend.transaction_models import Transaction
from backend.transfer_core import execute_transfer, TransferError
from main import app
from tests.db_helpers import build_schema

_ids = itertools.count(20000)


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
        db.add(BankAccount(
            user_email=email,
            bank_name="SBI",
            account_no=str(6000000000 + n),
            balance=balance,
            is_active=True,
        ))
        db.commit()


def balance_of(email):
    with SessionLocal() as db:
        return db.scalar(text(
            "SELECT balance FROM bank_accounts WHERE user_email = :email"
        ), {"email": email})


def counts():
    with SessionLocal() as db:
        return (
            db.query(Transaction).count(),
            db.query(JournalBatch).count(),
            db.query(JournalEntry).count(),
        )


def headers(key):
    return {
        "Authorization": f"Bearer {core.create_jwt('alice@test.com')}",
        "Idempotency-Key": key,
    }


def body(receiver="bob@test.com", amount=100):
    return {
        "receiver_email": receiver,
        "amount": amount,
        "category": "test",
        "note": "idempotency test",
    }


async def post_many(requests):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        return await asyncio.gather(*[
            client.post("/send-money", json=payload, headers=request_headers)
            for payload, request_headers in requests
        ])


def test_concurrent_same_key_requests_create_one_transfer():
    make_user("alice@test.com", 1000)
    make_user("bob@test.com", 0)

    key = "concurrent-idempotency-key-0001"
    requests = [(body(), headers(key)) for _ in range(20)]

    responses = asyncio.run(post_many(requests))
    results = [response.json() for response in responses]

    assert sum(
        result.get("message") == "Transaction successful"
        for result in results
    ) == 1

    assert sum(
        result.get("message") == "Transaction already processed"
        for result in results
    ) == 19

    assert balance_of("alice@test.com") == 900
    assert balance_of("bob@test.com") == 100

    transaction_count, batch_count, entry_count = counts()
    assert transaction_count == 1
    assert batch_count == 1
    assert entry_count == 2


def test_failed_transfer_can_be_retried_with_same_key():
    make_user("alice@test.com", 50)
    make_user("bob@test.com", 0)

    key = "retry-after-failure-key-0001"

    first = asyncio.run(post_many([
        (body(amount=100), headers(key))
    ]))[0]

    assert first.json().get("error") == "Insufficient balance"
    assert balance_of("alice@test.com") == 50
    assert balance_of("bob@test.com") == 0
    assert counts() == (0, 0, 0)

    # Fund the sender, then retry the exact same request/key.
    with SessionLocal() as db:
        db.execute(text(
            "UPDATE bank_accounts SET balance = 200 "
            "WHERE user_email = 'alice@test.com'"
        ))
        db.commit()

    retry = asyncio.run(post_many([
        (body(amount=100), headers(key))
    ]))[0]

    assert retry.json().get("message") == "Transaction successful"
    assert balance_of("alice@test.com") == 100
    assert balance_of("bob@test.com") == 100
    assert counts() == (1, 1, 2)


def test_same_key_different_payload_is_rejected_without_extra_entries():
    make_user("alice@test.com", 1000)
    make_user("bob@test.com", 0)
    make_user("charlie@test.com", 0)

    key = "different-payload-key-0001"

    first = asyncio.run(post_many([
        (body("bob@test.com", 100), headers(key))
    ]))[0]

    assert first.json().get("message") == "Transaction successful"

    second = asyncio.run(post_many([
        (body("charlie@test.com", 100), headers(key))
    ]))[0]

    assert second.json()["status_code"] == 409
    assert "error" in second.json()

    assert balance_of("alice@test.com") == 900
    assert balance_of("bob@test.com") == 100
    assert balance_of("charlie@test.com") == 0
    assert counts() == (1, 1, 2)
