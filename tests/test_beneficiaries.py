
import pytest
from fastapi import HTTPException

from backend import core
from backend.beneficiary_service import BeneficiaryService
from backend.bank_account_models import BankAccount
from backend.beneficiary_models import Beneficiary, TransactionPIN
from backend.database import SessionLocal
from backend.models import User

from tests.db_helpers import build_schema


@pytest.fixture(autouse=True)
def fresh_database(monkeypatch):
    monkeypatch.setattr(core, "BCRYPT_ROUNDS", 4)
    build_schema()
    yield


@pytest.fixture
def service():
    return BeneficiaryService()


@pytest.fixture
def users():
    sender = "sender@example.com"
    recipient = "recipient@example.com"
    other = "other@example.com"

    with SessionLocal() as db:
        for email in (sender, recipient, other):
            db.add(
                User(
                    name=email.split("@")[0],
                    email=email,
                    password="x",
                    phone_no="1",
                    aadhaar_no="123456789012",
                )
            )

        db.add(
            BankAccount(
                user_email=sender,
                bank_name="SBI",
                account_no="5000000001",
                balance=10000,
                is_active=True,
                account_status="ACTIVE",
            )
        )
        db.add(
            BankAccount(
                user_email=recipient,
                bank_name="SBI",
                account_no="5000000002",
                balance=1000,
                is_active=True,
                account_status="ACTIVE",
            )
        )
        db.commit()

    return {
        "sender": sender,
        "recipient": recipient,
        "other": other,
    }


def test_create_beneficiary(service, users):
    with SessionLocal() as db:
        beneficiary = service.create_beneficiary(
            db,
            users["sender"],
            users["recipient"],
            "Friend",
        )

        assert beneficiary.id is not None
        assert beneficiary.owner_email == users["sender"]
        assert beneficiary.recipient_email == users["recipient"]
        assert beneficiary.nickname == "Friend"


def test_list_beneficiaries_is_owner_scoped(service, users):
    with SessionLocal() as db:
        service.create_beneficiary(
            db, users["sender"], users["recipient"]
        )

        assert len(service.list_beneficiaries(db, users["sender"])) == 1
        assert service.list_beneficiaries(db, users["other"]) == []


def test_delete_beneficiary_only_by_owner(service, users):
    with SessionLocal() as db:
        beneficiary = service.create_beneficiary(
            db, users["sender"], users["recipient"]
        )

        with pytest.raises(HTTPException) as exc:
            service.delete_beneficiary(
                db, users["other"], beneficiary.id
            )

        assert exc.value.status_code == 404

        result = service.delete_beneficiary(
            db, users["sender"], beneficiary.id
        )
        assert result["message"] == "Beneficiary deleted successfully"


def test_cannot_add_self_as_beneficiary(service, users):
    with SessionLocal() as db:
        with pytest.raises(HTTPException) as exc:
            service.create_beneficiary(
                db, users["sender"], users["sender"]
            )

        assert exc.value.status_code == 400


def test_recipient_must_exist(service, users):
    with SessionLocal() as db:
        with pytest.raises(HTTPException) as exc:
            service.create_beneficiary(
                db, users["sender"], "missing@example.com"
            )

        assert exc.value.status_code == 404


def test_recipient_must_have_active_account(service, users):
    with SessionLocal() as db:
        account = db.query(BankAccount).filter(
            BankAccount.user_email == users["recipient"]
        ).one()

        account.account_status = "FROZEN"
        db.commit()

        with pytest.raises(HTTPException) as exc:
            service.create_beneficiary(
                db, users["sender"], users["recipient"]
            )

        assert exc.value.status_code == 400


def test_duplicate_beneficiary_is_rejected(service, users):
    with SessionLocal() as db:
        service.create_beneficiary(
            db, users["sender"], users["recipient"]
        )

        with pytest.raises(HTTPException) as exc:
            service.create_beneficiary(
                db, users["sender"], users["recipient"]
            )

        assert exc.value.status_code == 409


def test_setup_and_verify_transaction_pin(service, users):
    with SessionLocal() as db:
        result = service.setup_pin(db, users["sender"], "123456")
        assert "successfully" in result["message"]

        assert service.verify_pin(
            db, users["sender"], "123456"
        ) is True


def test_duplicate_pin_setup_is_rejected(service, users):
    with SessionLocal() as db:
        service.setup_pin(db, users["sender"], "123456")

        with pytest.raises(HTTPException) as exc:
            service.setup_pin(db, users["sender"], "654321")

        assert exc.value.status_code == 409


def test_wrong_pin_increments_failed_attempts(service, users):
    with SessionLocal() as db:
        service.setup_pin(db, users["sender"], "123456")

        with pytest.raises(HTTPException) as exc:
            service.verify_pin(db, users["sender"], "000000")

        assert exc.value.status_code == 401

        record = db.query(TransactionPIN).filter(
            TransactionPIN.user_email == users["sender"]
        ).one()

        assert record.failed_attempts == 1


def test_fifth_wrong_pin_locks_account(service, users):
    with SessionLocal() as db:
        service.setup_pin(db, users["sender"], "123456")

        for attempt in range(5):
            with pytest.raises(HTTPException) as exc:
                service.verify_pin(
                    db, users["sender"], "000000"
                )

            if attempt < 4:
                assert exc.value.status_code == 401
            else:
                assert exc.value.status_code == 423

        record = db.query(TransactionPIN).filter(
            TransactionPIN.user_email == users["sender"]
        ).one()

        assert record.failed_attempts == 5
        assert record.locked_until is not None


def test_correct_pin_resets_failed_attempts(service, users):
    with SessionLocal() as db:
        service.setup_pin(db, users["sender"], "123456")

        with pytest.raises(HTTPException):
            service.verify_pin(db, users["sender"], "000000")

        assert service.verify_pin(
            db, users["sender"], "123456"
        ) is True

        record = db.query(TransactionPIN).filter(
            TransactionPIN.user_email == users["sender"]
        ).one()

        assert record.failed_attempts == 0
        assert record.locked_until is None


def test_change_pin_requires_current_pin(service, users):
    with SessionLocal() as db:
        service.setup_pin(db, users["sender"], "123456")

        with pytest.raises(HTTPException) as exc:
            service.change_pin(
                db,
                users["sender"],
                "000000",
                "654321",
            )

        assert exc.value.status_code == 401

        service.change_pin(
            db,
            users["sender"],
            "123456",
            "654321",
        )

        assert service.verify_pin(
            db, users["sender"], "654321"
        ) is True

        with pytest.raises(HTTPException):
            service.verify_pin(
                db, users["sender"], "123456"
            )
