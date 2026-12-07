
import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from backend.database import Base, engine
from backend.schema_check import (alembic_config, check_schema_is_current,
                                  current_revision, expected_revision)
from tests.db_helpers import build_schema, reset_schema

# The tables exactly as the OLD code's create_all() built them (INTEGER / FLOAT money,
# no CHECK constraint, no alembic_version table).
LEGACY_DDL = """
CREATE TABLE users (id SERIAL PRIMARY KEY, name VARCHAR, email VARCHAR UNIQUE,
    password VARCHAR, phone_no VARCHAR, aadhaar_no VARCHAR, is_verified BOOLEAN);
CREATE INDEX ix_users_id ON users (id);
CREATE TABLE bank_accounts (id SERIAL PRIMARY KEY, user_email VARCHAR, bank_name VARCHAR,
    account_no VARCHAR UNIQUE, balance INTEGER, is_active BOOLEAN);
CREATE INDEX ix_bank_accounts_id ON bank_accounts (id);
CREATE INDEX ix_bank_accounts_user_email ON bank_accounts (user_email);
CREATE TABLE transactions (id SERIAL PRIMARY KEY, sender_email VARCHAR, receiver_email VARCHAR,
    sender_account_no VARCHAR, receiver_account_no VARCHAR, amount INTEGER, category VARCHAR,
    status VARCHAR, note VARCHAR, created_at TIMESTAMP);
CREATE TABLE scheduled_payments (id SERIAL PRIMARY KEY, sender_email VARCHAR,
    receiver_email VARCHAR, amount DOUBLE PRECISION, category VARCHAR, note VARCHAR,
    scheduled_time TIMESTAMP, status VARCHAR);
"""

LEGACY_DATA = """
INSERT INTO users (name,email,password,phone_no,aadhaar_no,is_verified)
    VALUES ('Bhumika','b@x.com','x','1','111111111111',true);
INSERT INTO bank_accounts (user_email,bank_name,account_no,balance,is_active) VALUES
    ('b@x.com','SBI','1000000001',9450,true),
    ('c@x.com','HDFC','1000000002',50,true),
    ('d@x.com','ICICI','1000000003',0,false);
INSERT INTO transactions (sender_email,receiver_email,sender_account_no,receiver_account_no,
    amount,category,status,note,created_at)
    VALUES ('b@x.com','c@x.com','1000000001','1000000002',50,'food','Sucessfull Transaction','lunch',now());
INSERT INTO scheduled_payments (sender_email,receiver_email,amount,category,note,scheduled_time,status)
    VALUES ('b@x.com','c@x.com',50.0,'rent','n',now(),'completed'),
           ('b@x.com','c@x.com',0.1,'x','n',now(),'pending'),
           ('b@x.com','c@x.com',12.345,'x','n',now(),'pending');
"""


def sql(statement, **params):
    with engine.begin() as c:
        result = c.execute(text(statement), params)
        return result.fetchall() if result.returns_rows else []   # UPDATE/INSERT/DROP return no rows


def column_type(table, column):
    row = sql("""SELECT data_type, numeric_precision, numeric_scale FROM information_schema.columns
                 WHERE table_name = :t AND column_name = :c""", t=table, c=column)[0]
    return tuple(row)


@pytest.fixture
def legacy_db():
    reset_schema()
    with engine.begin() as c:
        c.exec_driver_sql(LEGACY_DDL)
        c.exec_driver_sql(LEGACY_DATA)
    yield
    build_schema()          # leave a normal schema behind for the next test module


def upgrade_legacy():
    command.upgrade(alembic_config(), "head")


# ============================================ upgrading a database that has data
def test_existing_data_survives_the_upgrade(legacy_db):
    upgrade_legacy()
    balances = dict(sql("SELECT user_email, balance FROM bank_accounts"))
    assert str(balances["b@x.com"]) == "9450.00"
    assert str(balances["c@x.com"]) == "50.00"
    assert str(balances["d@x.com"]) == "0.00"
    assert [str(r[0]) for r in sql("SELECT amount FROM transactions")] == ["50.00"]
    assert sql("SELECT count(*) FROM users")[0][0] == 1          # nothing was dropped or recreated
    assert sql("SELECT email FROM users")[0][0] == "b@x.com"


def test_money_columns_become_numeric_18_2(legacy_db):
    for table, column in [("bank_accounts", "balance"), ("transactions", "amount"),
                          ("scheduled_payments", "amount")]:
        assert column_type(table, column)[0] != "numeric"        # legacy: integer / double
    upgrade_legacy()
    for table, column in [("bank_accounts", "balance"), ("transactions", "amount"),
                          ("scheduled_payments", "amount")]:
        assert column_type(table, column) == ("numeric", 18, 2)


def test_floats_are_rounded_to_whole_cents(legacy_db):
    upgrade_legacy()
    amounts = [str(r[0]) for r in sql("SELECT amount FROM scheduled_payments ORDER BY id")]
    assert amounts == ["50.00", "0.10", "12.35"]                 # 0.1 -> 0.10, 12.345 -> 12.35


def test_balance_check_constraint_is_added_and_enforced(legacy_db):
    upgrade_legacy()
    with engine.begin() as c:
        with pytest.raises(IntegrityError) as e:
            c.execute(text("UPDATE bank_accounts SET balance = -0.01 WHERE user_email='b@x.com'"))
        assert "ck_balance_non_negative" in str(e.value)


def test_upgrade_records_the_version_and_running_it_twice_is_harmless(legacy_db):
    upgrade_legacy()
    assert current_revision() == expected_revision() == "0007"
    upgrade_legacy()                                             # no error, no change
    assert str(sql("SELECT balance FROM bank_accounts WHERE user_email='b@x.com'")[0][0]) == "9450.00"


def test_a_negative_balance_stops_the_migration_before_changing_anything(legacy_db):
    sql("UPDATE bank_accounts SET balance = -5 WHERE user_email='d@x.com'")
    with pytest.raises(RuntimeError) as e:
        upgrade_legacy()
    assert "NEGATIVE balance" in str(e.value)
    assert column_type("bank_accounts", "balance")[0] == "integer"    # untouched
    assert sql("SELECT count(*) FROM bank_accounts")[0][0] == 3       # data intact


# ============================================================ a brand-new database
def test_fresh_database_gets_every_table_from_the_migrations():
    build_schema()
    tables = {r[0] for r in sql("SELECT table_name FROM information_schema.tables "
                                "WHERE table_schema='public'")}
    assert {
               "users",
               "bank_accounts",
               "transactions",
               "scheduled_payments",
               "transfer_holds",
               "beneficiaries",
               "transaction_pins",
               "alembic_version",
           } <= tables
    assert current_revision() == expected_revision()


def test_models_and_migrations_agree_so_no_migration_was_forgotten():
    """If someone changes a model without writing a migration, this fails."""
    build_schema()
    with engine.connect() as conn:
        diffs = compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}),
                                 Base.metadata)
    assert diffs == [], f"models and database differ, add a migration: {diffs}"


# ========================================================== downgrade / round trip
def test_downgrade_and_upgrade_again_round_trips():
    build_schema()
    sql("INSERT INTO bank_accounts (user_email,bank_name,account_no,balance,is_active) "
        "VALUES ('a@x.com','SBI','1',10.50,true)")
    command.downgrade(alembic_config(), "0001")
    assert column_type("bank_accounts", "balance")[0] == "integer"    # (the cents are lost: documented)
    command.upgrade(alembic_config(), "head")
    assert column_type("bank_accounts", "balance") == ("numeric", 18, 2)
    build_schema()


def test_sql_preview_mode_prints_the_statements_without_touching_the_database(capsys):
    build_schema()
    command.downgrade(alembic_config(), "0001")
    command.upgrade(alembic_config(), "0001:0002", sql=True)          # preview only
    out = capsys.readouterr().out
    assert "ALTER TABLE bank_accounts ALTER COLUMN balance TYPE NUMERIC(18, 2)" in out
    assert column_type("bank_accounts", "balance")[0] == "integer"     # nothing was executed
    build_schema()


# ======================================================== the startup safety check
def test_app_starts_only_when_the_schema_is_current():
    build_schema()
    check_schema_is_current()                                     # no exception


@pytest.mark.parametrize("how", ["never migrated", "one migration behind"])
def test_startup_refuses_an_out_of_date_database(how):
    build_schema()
    if how == "never migrated":
        sql("DROP TABLE alembic_version")
    else:
        command.downgrade(alembic_config(), "0001")
    with pytest.raises(RuntimeError) as e:
        check_schema_is_current()
    assert "alembic upgrade head" in str(e.value)
    build_schema()
