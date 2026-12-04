"""Helpers for the tests that need the real PostgreSQL test database."""
import itertools

from alembic import command
from sqlalchemy import select, text

from backend.bank_account_models import BankAccount
from backend.database import SessionLocal, engine
from backend.models import User
from backend.schema_check import alembic_config

_ids = itertools.count(1)


def reset_schema():
    """Empty the test database. Safe: conftest guarantees a *_test database."""
    with engine.begin() as c:
        c.execute(text("DROP SCHEMA public CASCADE"))
        c.execute(text("CREATE SCHEMA public"))


def build_schema():
    """Fresh schema built by the REAL Alembic migrations, so every test run also
    proves that the migrations produce a working database."""
    reset_schema()
    command.upgrade(alembic_config(), "head")


def make_user(email, balance=0, bank="SBI"):
    n = next(_ids) + 5000
    with SessionLocal() as db:
        db.add(User(name=email.split("@")[0], email=email, password="x",
                    phone_no="1", aadhaar_no=f"{n:012d}"))
        acct = BankAccount(user_email=email, bank_name=bank,
                           account_no=f"{4000000000 + n}", balance=balance, is_active=True)
        db.add(acct)
        db.commit()
        return acct.id


def balance_of(email):
    with SessionLocal() as db:
        return db.scalar(select(BankAccount.balance).where(
            BankAccount.user_email == email, BankAccount.is_active == True))  # noqa: E712
