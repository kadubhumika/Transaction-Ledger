"""Create immutable double-entry ledger and opening-balance journals."""
from alembic import op
import sqlalchemy as sa

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

def upgrade():
    op.create_table(
        "ledger_accounts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("code", sa.String(64), nullable=False, unique=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("account_type", sa.String(20), nullable=False),
        sa.Column("bank_account_id", sa.Integer(), sa.ForeignKey("bank_accounts.id", ondelete="RESTRICT"), nullable=True),
        sa.UniqueConstraint("bank_account_id", name="uq_ledger_bank_account"),
    )
    op.create_table(
        "journal_batches",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source_type", sa.String(32), nullable=False),
        sa.Column("source_id", sa.String(128), nullable=False),
        sa.Column("description", sa.String(255), nullable=False),
        sa.Column("reversal_of_id", sa.Integer(), sa.ForeignKey("journal_batches.id", ondelete="RESTRICT"), nullable=True, unique=True),
        sa.Column("posted_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("source_type", "source_id", name="uq_journal_source"),
    )
    op.create_table(
        "journal_entries",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("journal_id", sa.Integer(), sa.ForeignKey("journal_batches.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("ledger_account_id", sa.Integer(), sa.ForeignKey("ledger_accounts.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("direction", sa.String(6), nullable=False),
        sa.Column("amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("amount > 0", name="ck_journal_amount_positive"),
        sa.CheckConstraint("direction IN ('DEBIT', 'CREDIT')", name="ck_journal_direction"),
    )
    op.create_index("ix_journal_account_posted", "journal_entries", ["ledger_account_id", "id"])

    # Create a customer ledger account for every existing bank account.
    op.execute("""INSERT INTO ledger_accounts (code, name, account_type, bank_account_id)
                  SELECT 'CUSTOMER-' || id::text, 'Customer account ' || account_no, 'CUSTOMER', id
                  FROM bank_accounts""")
    op.execute("""INSERT INTO ledger_accounts (code, name, account_type, bank_account_id)
                  VALUES ('OPENING-EQUITY', 'Opening balance equity', 'EQUITY', NULL)""")
    # Preserve all balances that existed before the ledger was introduced.
    op.execute("""INSERT INTO journal_batches (source_type, source_id, description)
                  SELECT 'OPENING', id::text, 'Opening balance migration' FROM bank_accounts WHERE balance > 0""")
    op.execute("""INSERT INTO journal_entries (journal_id, ledger_account_id, direction, amount)
                  SELECT jb.id, la.id, 'CREDIT', ba.balance
                  FROM bank_accounts ba JOIN ledger_accounts la ON la.bank_account_id = ba.id
                  JOIN journal_batches jb ON jb.source_type='OPENING' AND jb.source_id=ba.id::text
                  WHERE ba.balance > 0""")
    op.execute("""INSERT INTO journal_entries (journal_id, ledger_account_id, direction, amount)
                  SELECT jb.id, equity.id, 'DEBIT', ba.balance
                  FROM bank_accounts ba JOIN journal_batches jb ON jb.source_type='OPENING' AND jb.source_id=ba.id::text
                  CROSS JOIN ledger_accounts equity WHERE equity.code='OPENING-EQUITY' AND ba.balance > 0""")

    # Database-level protection: even direct SQL cannot edit/delete posted history.
    op.execute("""CREATE OR REPLACE FUNCTION prevent_journal_mutation() RETURNS trigger AS $$
                  BEGIN RAISE EXCEPTION 'Posted ledger records are append-only'; END;
                  $$ LANGUAGE plpgsql""")
    op.execute("CREATE TRIGGER journal_entries_immutable BEFORE UPDATE OR DELETE ON journal_entries FOR EACH ROW EXECUTE FUNCTION prevent_journal_mutation()")
    op.execute("CREATE TRIGGER journal_batches_immutable BEFORE UPDATE OR DELETE ON journal_batches FOR EACH ROW EXECUTE FUNCTION prevent_journal_mutation()")

def downgrade():
    op.execute("DROP TRIGGER IF EXISTS journal_batches_immutable ON journal_batches")
    op.execute("DROP TRIGGER IF EXISTS journal_entries_immutable ON journal_entries")
    op.execute("DROP FUNCTION IF EXISTS prevent_journal_mutation()")
    op.drop_index("ix_journal_account_posted", table_name="journal_entries")
    op.drop_table("journal_entries")
    op.drop_table("journal_batches")
    op.drop_table("ledger_accounts")
