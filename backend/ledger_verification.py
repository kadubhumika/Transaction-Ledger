from decimal import Decimal
from sqlalchemy import select, func
from backend.ledger_models import LedgerAccount, JournalEntry, JournalBatch
from backend.bank_account_models import BankAccount

def ledger_balance(db, ledger_account_id):
    debit = db.execute(select(func.coalesce(func.sum(JournalEntry.amount), 0)).where(JournalEntry.ledger_account_id == ledger_account_id, JournalEntry.direction == "DEBIT")).scalar_one()
    credit = db.execute(select(func.coalesce(func.sum(JournalEntry.amount), 0)).where(JournalEntry.ledger_account_id == ledger_account_id, JournalEntry.direction == "CREDIT")).scalar_one()
    return Decimal(credit) - Decimal(debit)

def verify_account_balance(db, bank_account_id):
    ledger = db.execute(select(LedgerAccount).where(LedgerAccount.bank_account_id == bank_account_id)).scalar_one_or_none()
    account = db.get(BankAccount, bank_account_id)
    if account is None: raise ValueError("Bank account not found")
    if ledger is None: return {"matches": False, "ledger_balance": "0.00", "stored_balance": str(account.balance), "reason": "Ledger account missing"}
    calculated = ledger_balance(db, ledger.id)
    stored = Decimal(account.balance)
    return {"matches": calculated == stored, "ledger_balance": str(calculated), "stored_balance": str(stored)}

def verify_all_batches(db):
    results=[]
    batches=db.execute(select(JournalBatch).order_by(JournalBatch.id)).scalars().all()
    for batch in batches:
        debit=db.execute(select(func.coalesce(func.sum(JournalEntry.amount),0)).where(JournalEntry.journal_id==batch.id, JournalEntry.direction=="DEBIT")).scalar_one()
        credit=db.execute(select(func.coalesce(func.sum(JournalEntry.amount),0)).where(JournalEntry.journal_id==batch.id, JournalEntry.direction=="CREDIT")).scalar_one()
        if Decimal(debit) != Decimal(credit) or Decimal(debit) <= 0:
            results.append({"journal_id":batch.id,"balanced":False,"debits":str(debit),"credits":str(credit)})
    return results
