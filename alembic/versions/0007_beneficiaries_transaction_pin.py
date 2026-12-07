
from alembic import op
import sqlalchemy as sa


revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "beneficiaries",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "owner_email",
            sa.String(),
            sa.ForeignKey("users.email", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "recipient_email",
            sa.String(),
            sa.ForeignKey("users.email", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("nickname", sa.String(length=80), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.UniqueConstraint(
            "owner_email",
            "recipient_email",
            name="uq_beneficiary_owner_recipient",
        ),
    )

    op.create_index("ix_beneficiaries_id", "beneficiaries", ["id"])
    op.create_index(
        "ix_beneficiaries_owner_email",
        "beneficiaries",
        ["owner_email"],
    )
    op.create_index(
        "ix_beneficiaries_recipient_email",
        "beneficiaries",
        ["recipient_email"],
    )

    op.create_table(
        "transaction_pins",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_email",
            sa.String(),
            sa.ForeignKey("users.email", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("pin_hash", sa.String(length=255), nullable=False),
        sa.Column(
            "failed_attempts",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
        sa.Column(
            "locked_until",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "failed_attempts >= 0",
            name="ck_transaction_pin_failed_attempts",
        ),
    )

    op.create_index(
        "ix_transaction_pins_id",
        "transaction_pins",
        ["id"],
    )
    op.create_index(
        "ix_transaction_pins_user_email",
        "transaction_pins",
        ["user_email"],
        unique=True,
    )


def downgrade():
    op.drop_index(
        "ix_transaction_pins_user_email",
        table_name="transaction_pins",
    )
    op.drop_index(
        "ix_transaction_pins_id",
        table_name="transaction_pins",
    )
    op.drop_table("transaction_pins")

    op.drop_index(
        "ix_beneficiaries_recipient_email",
        table_name="beneficiaries",
    )
    op.drop_index(
        "ix_beneficiaries_owner_email",
        table_name="beneficiaries",
    )
    op.drop_index(
        "ix_beneficiaries_id",
        table_name="beneficiaries",
    )
    op.drop_table("beneficiaries")
