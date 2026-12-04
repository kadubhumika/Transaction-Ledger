
import sqlalchemy as sa
from alembic import context, op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def _needs_creating(table: str) -> bool:
    if context.is_offline_mode():          # `--sql` mode has no database to inspect
        return True
    return not sa.inspect(op.get_bind()).has_table(table)


def upgrade() -> None:
    if _needs_creating("users"):
        op.create_table(
            "users",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("name", sa.String(), nullable=True),
            sa.Column("email", sa.String(), nullable=True),
            sa.Column("password", sa.String(), nullable=True),
            sa.Column("phone_no", sa.String(), nullable=True),
            sa.Column("aadhaar_no", sa.String(), nullable=True),
            sa.Column("is_verified", sa.Boolean(), nullable=True),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("email"),
        )
        op.create_index("ix_users_id", "users", ["id"])

    if _needs_creating("bank_accounts"):
        op.create_table(
            "bank_accounts",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("user_email", sa.String(), nullable=True),
            sa.Column("bank_name", sa.String(), nullable=True),
            sa.Column("account_no", sa.String(), nullable=True),
            sa.Column("balance", sa.Integer(), nullable=True),
            sa.Column("is_active", sa.Boolean(), nullable=True),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("account_no"),
        )
        op.create_index("ix_bank_accounts_id", "bank_accounts", ["id"])
        op.create_index("ix_bank_accounts_user_email", "bank_accounts", ["user_email"])

    if _needs_creating("transactions"):
        op.create_table(
            "transactions",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("sender_email", sa.String(), nullable=True),
            sa.Column("receiver_email", sa.String(), nullable=True),
            sa.Column("sender_account_no", sa.String(), nullable=True),
            sa.Column("receiver_account_no", sa.String(), nullable=True),
            sa.Column("amount", sa.Integer(), nullable=True),
            sa.Column("category", sa.String(), nullable=True),
            sa.Column("status", sa.String(), nullable=True),
            sa.Column("note", sa.String(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.PrimaryKeyConstraint("id"),
        )

    if _needs_creating("scheduled_payments"):
        op.create_table(
            "scheduled_payments",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("sender_email", sa.String(), nullable=True),
            sa.Column("receiver_email", sa.String(), nullable=True),
            sa.Column("amount", sa.Float(), nullable=True),
            sa.Column("category", sa.String(), nullable=True),
            sa.Column("note", sa.String(), nullable=True),
            sa.Column("scheduled_time", sa.DateTime(), nullable=True),
            sa.Column("status", sa.String(), nullable=True),
            sa.PrimaryKeyConstraint("id"),
        )


def downgrade() -> None:
    # Dropping the original tables would destroy your data, so this is a no-op:
    # "downgrade to base" leaves the tables alone.
    pass
