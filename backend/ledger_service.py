"""Atomic double-entry posting helpers. Caller owns the SQL transaction."""
from decimal import Decimal
from sqlalchemy import select
from sqlalchemy import select, func
from sqlalchemy.exc import IntegrityError
from backend.ledger_models import LedgerAccount, JournalBatch, JournalEntry
from backend.bank_account_models import BankAccount

CENT = Decimal("0.01")

def _customer_ledger_account(db, account: BankAccount) -> LedgerAccount:
    row = db.execute(select(LedgerAccount).where(LedgerAccount.bank_account_id == account.id)).scalar_one_or_none()
    if row:
        return row
    row = LedgerAccount(code=f"CUSTOMER-{account.id}", name=f"Customer account {account.account_no}", account_type="CUSTOMER", bank_account_id=account.id)
    db.add(row); db.flush()
    return row

def post_entries(db, *, source_type, source_id, description, postings, reversal_of_id=None):
    """postings=[(LedgerAccount, 'DEBIT'|'CREDIT', Decimal)]. No commit here."""
    existing = db.execute(select(JournalBatch).where(JournalBatch.source_type == source_type, JournalBatch.source_id == str(source_id))).scalar_one_or_none()
    if existing:
        return existing
    debit = sum((Decimal(a) for _, d, a in postings if d == "DEBIT"), Decimal("0"))
    credit = sum((Decimal(a) for _, d, a in postings if d == "CREDIT"), Decimal("0"))
    if debit <= 0 or debit != credit:
        raise ValueError(f"Unbalanced journal: debits={debit}, credits={credit}")
    batch = JournalBatch(source_type=source_type, source_id=str(source_id), description=description, reversal_of_id=reversal_of_id)
    db.add(batch); db.flush()
    for account, direction, amount in postings:
        amount = Decimal(amount).quantize(CENT)
        if amount <= 0: raise ValueError("Journal amount must be positive")
        db.add(JournalEntry(journal_id=batch.id, ledger_account_id=account.id, direction=direction, amount=amount))
    db.flush()
    return batch

def post_transfer(db, *, transaction, sender, receiver):
    amount = Decimal(transaction.amount).quantize(CENT)
    debit_account = _customer_ledger_account(db, sender)
    credit_account = _customer_ledger_account(db, receiver)
    return post_entries(db, source_type="TRANSFER", source_id=transaction.id,
        description=f"Transfer {transaction.id}", postings=[(debit_account,"DEBIT",amount),(credit_account,"CREDIT",amount)])

def post_deposit(db, *, reference, account, amount, clearing_account_code="FUNDING-CLEARING"):
    amount = Decimal(amount).quantize(CENT)
    customer = _customer_ledger_account(db, account)
    clearing = db.execute(select(LedgerAccount).where(LedgerAccount.code == clearing_account_code)).scalar_one_or_none()
    if clearing is None:
        clearing = LedgerAccount(code=clearing_account_code, name="Funding clearing", account_type="CLEARING")
        db.add(clearing); db.flush()
    return post_entries(db, source_type="DEPOSIT", source_id=reference, description="Account funding", postings=[(clearing,"DEBIT",amount),(customer,"CREDIT",amount)])

def reverse_journal(db, *, journal_id, reason):
    original = db.get(JournalBatch, journal_id)
    if original is None: raise ValueError("Original journal not found")
    if original.reversal_of_id is not None: raise ValueError("A reversal cannot itself be reversed")
    entries = db.execute(select(JournalEntry).where(JournalEntry.journal_id == journal_id).order_by(JournalEntry.id)).scalars().all()
    if not entries: raise ValueError("Original journal has no entries")
    postings = []
    for entry in entries:
        ledger_account = db.get(LedgerAccount, entry.ledger_account_id)
        reverse_direction = "CREDIT" if entry.direction == "DEBIT" else "DEBIT"
        postings.append((ledger_account, reverse_direction, entry.amount))
        # Keep the materialized bank balance in sync with the compensating journal.
        if ledger_account.bank_account_id is not None:
            bank_account = db.execute(
                select(BankAccount).where(BankAccount.id == ledger_account.bank_account_id).with_for_update()
            ).scalar_one()
            if reverse_direction == "CREDIT":
                bank_account.balance += entry.amount
            else:
                if bank_account.balance < entry.amount:
                    raise ValueError("Reversal would make the account balance negative")
                bank_account.balance -= entry.amount
    return post_entries(db, source_type="REVERSAL", source_id=journal_id, description=f"Reversal: {reason}", postings=postings, reversal_of_id=journal_id)
