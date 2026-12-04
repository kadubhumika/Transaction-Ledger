
import sqlalchemy as sa
from alembic import context, op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

MONEY = sa.Numeric(18, 2)


def upgrade() -> None:
    bind = op.get_bind()

    if not context.is_offline_mode():
        # Fail with a clear message BEFORE changing anything.
        negative = bind.execute(
            sa.text("SELECT count(*) FROM bank_accounts WHERE balance < 0")
        ).scalar()
        if negative:
            raise RuntimeError(
                f"{negative} account(s) have a NEGATIVE balance. Fix them first "
                "(SELECT * FROM bank_accounts WHERE balance < 0), then run this again."
            )

    op.alter_column(
        "bank_accounts", "balance",
        existing_type=sa.Integer(), type_=MONEY, existing_nullable=True,
        postgresql_using="balance::numeric(18,2)",
    )
    op.alter_column(
        "transactions", "amount",
        existing_type=sa.Integer(), type_=MONEY, existing_nullable=True,
        postgresql_using="amount::numeric(18,2)",
    )
    op.alter_column(
        "scheduled_payments", "amount",
        existing_type=sa.Float(), type_=MONEY, existing_nullable=True,
        postgresql_using="round(amount::numeric, 2)",
    )

    already_there = False
    if not context.is_offline_mode():
        already_there = bool(bind.execute(sa.text(
            "SELECT 1 FROM pg_constraint WHERE conname = 'ck_balance_non_negative'"
        )).scalar())
    if not already_there:
        op.create_check_constraint(
            "ck_balance_non_negative", "bank_accounts", "balance >= 0"
        )


def downgrade() -> None:
    """WARNING: going back loses the cents (balances are rounded to whole units)."""
    op.drop_constraint("ck_balance_non_negative", "bank_accounts", type_="check")
    op.alter_column(
        "scheduled_payments", "amount",
        existing_type=MONEY, type_=sa.Float(), existing_nullable=True,
        postgresql_using="amount::double precision",
    )
    op.alter_column(
        "transactions", "amount",
        existing_type=MONEY, type_=sa.Integer(), existing_nullable=True,
        postgresql_using="round(amount)::integer",
    )
    op.alter_column(
        "bank_accounts", "balance",
        existing_type=MONEY, type_=sa.Integer(), existing_nullable=True,
        postgresql_using="round(balance)::integer",
    )
