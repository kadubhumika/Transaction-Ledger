
import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "bank_accounts",
        sa.Column("account_status", sa.String(length=10), nullable=False, server_default="ACTIVE"),
    )
    op.add_column(
        "bank_accounts",
        sa.Column("held_balance", sa.Numeric(18, 2), nullable=False, server_default="0"),
    )
    op.create_check_constraint(
        "ck_held_balance_non_negative", "bank_accounts", "held_balance >= 0"
    )
    op.create_check_constraint(
        "ck_held_balance_lte_balance", "bank_accounts", "held_balance <= balance"
    )
    op.create_check_constraint(
        "ck_bank_account_status", "bank_accounts",
        "account_status IN ('ACTIVE', 'FROZEN', 'CLOSED')",
    )

    op.add_column("transactions", sa.Column("idempotency_key", sa.String(length=128), nullable=True))
    op.add_column("transactions", sa.Column("request_hash", sa.String(length=64), nullable=True))
    op.add_column(
        "transactions",
        sa.Column("risk_score", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_unique_constraint(
        "uq_transaction_sender_idempotency",
        "transactions", ["sender_email", "idempotency_key"],
    )

    op.create_table(
        "transfer_holds",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "transaction_id", sa.Integer(),
            sa.ForeignKey("transactions.id", ondelete="RESTRICT"), nullable=False,
        ),
        sa.Column(
            "account_id", sa.Integer(),
            sa.ForeignKey("bank_accounts.id", ondelete="RESTRICT"), nullable=False,
        ),
        sa.Column("amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False, server_default="PENDING"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("settled_at", sa.DateTime(), nullable=True),
        sa.CheckConstraint("amount > 0", name="ck_transfer_hold_amount_positive"),
        sa.CheckConstraint("status IN ('PENDING', 'SETTLED', 'RELEASED')", name="ck_transfer_hold_status"),
    )
    op.create_index("ix_transfer_holds_account_id", "transfer_holds", ["account_id"])
    op.create_index("ix_transfer_holds_transaction_id", "transfer_holds", ["transaction_id"])


def downgrade() -> None:
    op.drop_index("ix_transfer_holds_transaction_id", table_name="transfer_holds")
    op.drop_index("ix_transfer_holds_account_id", table_name="transfer_holds")
    op.drop_table("transfer_holds")
    op.drop_constraint("uq_transaction_sender_idempotency", "transactions", type_="unique")
    op.drop_column("transactions", "risk_score")
    op.drop_column("transactions", "request_hash")
    op.drop_column("transactions", "idempotency_key")
    op.drop_constraint("ck_bank_account_status", "bank_accounts", type_="check")
    op.drop_constraint("ck_held_balance_lte_balance", "bank_accounts", type_="check")
    op.drop_constraint("ck_held_balance_non_negative", "bank_accounts", type_="check")
    op.drop_column("bank_accounts", "held_balance")
    op.drop_column("bank_accounts", "account_status")
