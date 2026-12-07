import logging
from sqlalchemy import select
from backend.bank_account_models import BankAccount
from backend.ledger_models import LedgerAccount
from backend.ledger_verification import verify_account_balance, verify_all_batches
from backend.redis_cache import RedisCache

log=logging.getLogger("ledger.reconciliation")

def reconcile(db, *, check_cache=True):
    report={"balanced_journals":True,"accounts_match":True,"cache_matches":True,"journal_errors":[],"account_errors":[],"cache_errors":[]}
    report["journal_errors"]=verify_all_batches(db)
    report["balanced_journals"]=not report["journal_errors"]
    cache=RedisCache()
    accounts=db.execute(select(BankAccount).order_by(BankAccount.id)).scalars().all()
    for account in accounts:
        result=verify_account_balance(db, account.id)
        if not result["matches"]:
            report["accounts_match"]=False
            report["account_errors"].append({"account_id":account.id,**result})
        if check_cache:
            try:
                cached=cache.get_balance(account.user_email)
                if cached is not None and str(cached) != str(account.balance):
                    report["cache_matches"]=False
                    report["cache_errors"].append({"account_id":account.id,"cached":str(cached),"database":str(account.balance)})
            except Exception as exc:
                report["cache_matches"]=False
                report["cache_errors"].append({"account_id":account.id,"error":type(exc).__name__})
    report["ok"]=report["balanced_journals"] and report["accounts_match"] and report["cache_matches"]
    if not report["ok"]: log.error("Ledger reconciliation discrepancy: %s", report)
    return report
