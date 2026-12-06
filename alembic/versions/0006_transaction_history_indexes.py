"""Add indexes for account-scoped transaction history ordering."""
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade():
    op.create_index(
        "ix_transactions_sender_history",
        "transactions",
        ["sender_account_no", "created_at", "id"],
    )
    op.create_index(
        "ix_transactions_receiver_history",
        "transactions",
        ["receiver_account_no", "created_at", "id"],
    )


def downgrade():
    op.drop_index("ix_transactions_receiver_history", table_name="transactions")
    op.drop_index("ix_transactions_sender_history", table_name="transactions")
