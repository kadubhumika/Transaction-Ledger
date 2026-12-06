"""Add recurring payment schedules and idempotent occurrences."""

from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "recurring_payments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("sender_email", sa.String(), nullable=False),
        sa.Column("receiver_email", sa.String(), nullable=False),
        sa.Column("amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("category", sa.String(), nullable=False),
        sa.Column("note", sa.String(), nullable=True),
        sa.Column("frequency", sa.String(10), nullable=False),
        sa.Column("next_run_at", sa.DateTime(), nullable=False),
        sa.Column("status", sa.String(12), nullable=False, server_default="ACTIVE"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("retry_delay_seconds", sa.Integer(), nullable=False, server_default="60"),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("amount > 0", name="ck_recurring_amount_positive"),
        sa.CheckConstraint(
            "frequency IN ('DAILY', 'WEEKLY', 'MONTHLY')",
            name="ck_recurring_frequency",
        ),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'PAUSED', 'CANCELLED')",
            name="ck_recurring_status",
        ),
        sa.CheckConstraint("max_attempts > 0", name="ck_recurring_max_attempts"),
        sa.CheckConstraint(
            "retry_delay_seconds > 0", name="ck_recurring_retry_delay_positive"
        ),
    )
    op.create_index("ix_recurring_payments_sender_email", "recurring_payments", ["sender_email"])
    op.create_index("ix_recurring_due", "recurring_payments", ["status", "next_run_at"])

    op.create_table(
        "recurring_payment_occurrences",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "recurring_payment_id", sa.Integer(),
            sa.ForeignKey("recurring_payments.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("scheduled_for", sa.DateTime(), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("status", sa.String(12), nullable=False, server_default="RETRY"),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "transaction_id", sa.Integer(),
            sa.ForeignKey("transactions.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("next_retry_at", sa.DateTime(), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint(
            "recurring_payment_id", "scheduled_for",
            name="uq_recurring_occurrence_date",
        ),
        sa.UniqueConstraint("idempotency_key", name="uq_recurring_occurrence_idempotency"),
        sa.CheckConstraint(
            "status IN ('RETRY', 'SUCCEEDED', 'FAILED')",
            name="ck_recurring_occurrence_status",
        ),
    )
    op.create_index(
        "ix_recurring_occurrence_retry",
        "recurring_payment_occurrences",
        ["status", "next_retry_at"],
    )


def downgrade():
    op.drop_index("ix_recurring_occurrence_retry", table_name="recurring_payment_occurrences")
    op.drop_table("recurring_payment_occurrences")
    op.drop_index("ix_recurring_due", table_name="recurring_payments")
    op.drop_index("ix_recurring_payments_sender_email", table_name="recurring_payments")
    op.drop_table("recurring_payments")
