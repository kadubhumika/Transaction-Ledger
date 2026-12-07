

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text

from backend import core, recurring_scheduler
from backend.bank_account_models import BankAccount
from backend.database import SessionLocal, engine
from backend.ledger_models import JournalBatch, JournalEntry
from backend.models import User
from backend.recurring_models import (
    RecurringPayment,
    RecurringPaymentOccurrence,
)
from backend.transaction_models import Transaction
from backend.transfer_core import TransferError
from main import app
from tests.db_helpers import balance_of, build_schema, make_user


# ------------------------------------------------------------
# Fixtures
# ------------------------------------------------------------

@pytest.fixture(scope="module", autouse=True)
def _tables():
    build_schema()


@pytest.fixture(autouse=True)
def clean_database():
    """Each test starts with an empty migrated test database."""
    with engine.begin() as connection:
        connection.execute(
            text("""
                TRUNCATE
                    users,
                    bank_accounts,
                    transactions,
                    scheduled_payments,
                    recurring_payments
                RESTART IDENTITY CASCADE
            """)
        )


@pytest.fixture
def client():
    # Do not use a context manager: we don't want the real scheduler started.
    return TestClient(app)


# ------------------------------------------------------------
# Helpers
# ------------------------------------------------------------

def auth(email):
    return {
        "Authorization": f"Bearer {core.create_jwt(email)}"
    }


def create_payment(
    client,
    sender,
    receiver,
    *,
    first_run_at=None,
    max_attempts=3,
    retry_delay_seconds=10,
):
    if first_run_at is None:
        first_run_at = datetime.utcnow() + timedelta(days=2)

    response = client.post(
        "/recurring-payments",
        headers=auth(sender),
        json={
            "receiver_email": receiver,
            "amount": "25.00",
            "category": "test-recurring",
            "note": "Integration test",
            "frequency": "DAILY",
            "first_run_at": first_run_at.isoformat(),
            "max_attempts": max_attempts,
            "retry_delay_seconds": retry_delay_seconds,
        },
    )

    assert response.status_code == 201, response.text
    return response.json()


def make_due(payment_id):
    """Move a payment's next execution time into the past."""
    with SessionLocal() as db:
        payment = db.get(RecurringPayment, payment_id)
        assert payment is not None
        payment.next_run_at = datetime.utcnow() - timedelta(minutes=1)
        db.commit()


def transaction_count(sender):
    with SessionLocal() as db:
        return db.scalar(
            select(func.count())
            .select_from(Transaction)
            .where(Transaction.sender_email == sender)
        )


def get_occurrence(payment_id):
    with SessionLocal() as db:
        return db.execute(
            select(RecurringPaymentOccurrence).where(
                RecurringPaymentOccurrence.recurring_payment_id == payment_id
            )
        ).scalar_one_or_none()


# ============================================================
# 1. API lifecycle: create -> pause -> resume -> cancel
# ============================================================

def test_recurring_payment_create_pause_resume_cancel(client):
    make_user("lifecycle_sender@example.com", balance=500)
    make_user("lifecycle_receiver@example.com", balance=0)

    payment = create_payment(
        client,
        "lifecycle_sender@example.com",
        "lifecycle_receiver@example.com",
    )

    payment_id = payment["id"]

    assert payment["status"] == "ACTIVE"

    response = client.post(
        f"/recurring-payments/{payment_id}/pause",
        headers=auth("lifecycle_sender@example.com"),
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "PAUSED"

    response = client.post(
        f"/recurring-payments/{payment_id}/resume",
        headers=auth("lifecycle_sender@example.com"),
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "ACTIVE"

    response = client.post(
        f"/recurring-payments/{payment_id}/cancel",
        headers=auth("lifecycle_sender@example.com"),
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "CANCELLED"

    # A cancelled payment cannot be resumed.
    response = client.post(
        f"/recurring-payments/{payment_id}/resume",
        headers=auth("lifecycle_sender@example.com"),
    )
    assert response.status_code == 409


# ============================================================
# 2. Ownership protection
# ============================================================

def test_user_cannot_modify_another_users_recurring_payment(client):
    make_user("owner@example.com", balance=500)
    make_user("receiver@example.com", balance=0)
    make_user("attacker@example.com", balance=500)

    payment = create_payment(
        client,
        "owner@example.com",
        "receiver@example.com",
    )

    payment_id = payment["id"]

    # Attacker must not be able to pause the owner's payment.
    response = client.post(
        f"/recurring-payments/{payment_id}/pause",
        headers=auth("attacker@example.com"),
    )
    assert response.status_code == 404

    # Attacker must not be able to cancel it either.
    response = client.post(
        f"/recurring-payments/{payment_id}/cancel",
        headers=auth("attacker@example.com"),
    )
    assert response.status_code == 404

    # Owner's payment remains active.
    with SessionLocal() as db:
        stored = db.get(RecurringPayment, payment_id)
        assert stored.status == "ACTIVE"


# ============================================================
# 3. Successful execution: balances + transaction + ledger
# ============================================================

def test_successful_execution_updates_balances_and_posts_ledger(client):
    sender = "success_sender@example.com"
    receiver = "success_receiver@example.com"

    make_user(sender, balance=500)
    make_user(receiver, balance=100)

    payment = create_payment(
        client,
        sender,
        receiver,
        first_run_at=datetime.utcnow() - timedelta(minutes=1),
    )

    payment_id = payment["id"]
    make_due(payment_id)

    summary = recurring_scheduler.execute_recurring_payments()

    assert summary["completed"] == 1
    assert balance_of(sender) == Decimal("475.00")
    assert balance_of(receiver) == Decimal("125.00")

    occurrence = get_occurrence(payment_id)

    assert occurrence is not None
    assert occurrence.status == "SUCCEEDED"
    assert occurrence.attempt_count == 1
    assert occurrence.transaction_id is not None
    assert occurrence.next_retry_at is None

    with SessionLocal() as db:
        transaction = db.get(Transaction, occurrence.transaction_id)

        assert transaction is not None
        assert transaction.sender_email == sender
        assert transaction.receiver_email == receiver
        assert Decimal(transaction.amount) == Decimal("25.00")

        batch = db.execute(
            select(JournalBatch).where(
                JournalBatch.source_type == "TRANSFER",
                JournalBatch.source_id == str(transaction.id),
            )
        ).scalar_one()

        entries = db.execute(
            select(JournalEntry).where(
                JournalEntry.journal_id == batch.id
            )
        ).scalars().all()

        assert len(entries) == 2

        debits = [
            entry for entry in entries
            if entry.direction == "DEBIT"
        ]
        credits = [
            entry for entry in entries
            if entry.direction == "CREDIT"
        ]

        assert len(debits) == 1
        assert len(credits) == 1
        assert Decimal(debits[0].amount) == Decimal("25.00")
        assert Decimal(credits[0].amount) == Decimal("25.00")


# ============================================================
# 4. Duplicate prevention
# ============================================================

def test_running_scheduler_twice_does_not_duplicate_same_occurrence(client):
    sender = "duplicate_sender@example.com"
    receiver = "duplicate_receiver@example.com"

    make_user(sender, balance=500)
    make_user(receiver, balance=0)

    payment = create_payment(
        client,
        sender,
        receiver,
        first_run_at=datetime.utcnow() - timedelta(minutes=1),
    )

    payment_id = payment["id"]
    make_due(payment_id)

    first = recurring_scheduler.execute_recurring_payments()

    assert first["completed"] == 1
    assert transaction_count(sender) == 1

    # The same scheduled occurrence must not execute again.
    second = recurring_scheduler.execute_recurring_payments()

    assert second["completed"] == 0
    assert transaction_count(sender) == 1

    occurrence = get_occurrence(payment_id)
    assert occurrence.status == "SUCCEEDED"
    assert occurrence.attempt_count == 1

    assert balance_of(sender) == Decimal("475.00")
    assert balance_of(receiver) == Decimal("25.00")


# ============================================================
# 5. Retry and terminal failure
# ============================================================

def test_failed_occurrence_retries_then_reaches_terminal_failure(
    client, monkeypatch
):
    sender = "retry_sender@example.com"
    receiver = "retry_receiver@example.com"

    make_user(sender, balance=500)
    make_user(receiver, balance=0)

    payment = create_payment(
        client,
        sender,
        receiver,
        first_run_at=datetime.utcnow() - timedelta(minutes=1),
        max_attempts=2,
        retry_delay_seconds=10,
    )

    payment_id = payment["id"]
    make_due(payment_id)

    def always_fail(*args, **kwargs):
        raise TransferError({"error": "Simulated transfer failure"})

    monkeypatch.setattr(
        recurring_scheduler,
        "transfer_in_txn",
        always_fail,
    )

    # First attempt: should be scheduled for retry.
    first = recurring_scheduler.execute_recurring_payments()

    assert first["retry"] == 1

    occurrence = get_occurrence(payment_id)

    assert occurrence.status == "RETRY"
    assert occurrence.attempt_count == 1
    assert occurrence.next_retry_at is not None
    assert occurrence.last_error == "Simulated transfer failure"

    # Make the retry due immediately.
    with SessionLocal() as db:
        occurrence = db.get(
            RecurringPaymentOccurrence,
            occurrence.id,
        )
        occurrence.next_retry_at = (
            datetime.utcnow() - timedelta(seconds=1)
        )
        db.commit()

    # Second attempt: max_attempts=2, so this must become terminal.
    second = recurring_scheduler.execute_recurring_payments()

    assert second["failed"] == 1

    occurrence = get_occurrence(payment_id)

    assert occurrence.status == "FAILED"
    assert occurrence.attempt_count == 2
    assert occurrence.next_retry_at is None

    # Failed transfers must not change balances or create transactions.
    assert transaction_count(sender) == 0
    assert balance_of(sender) == Decimal("500.00")
    assert balance_of(receiver) == Decimal("0.00")


# ============================================================
# 6. Scheduler concurrency
# ============================================================

def test_two_workers_cannot_execute_future_occurrence_early(
    client, monkeypatch
):
    sender = "concurrent_sender@example.com"
    receiver = "concurrent_receiver@example.com"

    make_user(sender, balance=500)
    make_user(receiver, balance=0)

    payment = create_payment(
        client,
        sender,
        receiver,
        first_run_at=datetime.utcnow() - timedelta(minutes=1),
    )

    payment_id = payment["id"]
    make_due(payment_id)

    original_run = recurring_scheduler._run_recurring_one

    # Both scheduler workers must select the due payment before either
    # worker starts processing it.
    selected_barrier = threading.Barrier(2)
    first_finished = threading.Event()
    counter_lock = threading.Lock()
    call_counter = {"value": 0}

    def controlled_run(selected_payment_id):
        selected_barrier.wait(timeout=10)

        with counter_lock:
            call_counter["value"] += 1
            order = call_counter["value"]

        if order == 1:
            try:
                return original_run(selected_payment_id)
            finally:
                first_finished.set()

        # Simulate the second worker processing its already-selected ID
        # after the first worker has completed and advanced next_run_at.
        assert first_finished.wait(timeout=10)
        return original_run(selected_payment_id)

    monkeypatch.setattr(
        recurring_scheduler,
        "_run_recurring_one",
        controlled_run,
    )

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(recurring_scheduler.execute_recurring_payments)
            for _ in range(2)
        ]
        results = [future.result(timeout=30) for future in futures]

    # Only the original due occurrence should execute.
    assert transaction_count(sender) == 1
    assert balance_of(sender) == Decimal("475.00")
    assert balance_of(receiver) == Decimal("25.00")

    occurrence = get_occurrence(payment_id)
    assert occurrence.status == "SUCCEEDED"
    assert occurrence.attempt_count == 1
