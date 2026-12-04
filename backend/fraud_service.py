from decimal import Decimal

from backend.config import settings
from backend.redis_cache import RedisCache

cache = RedisCache()


class FraudService:

    def __init__(self):

        self.VELOCITY_LIMIT = settings.FRAUD_VELOCITY_LIMIT   # max txns per minute
        self.AMOUNT_MULTIPLIER = 3                                         # anomaly threshold
        self.enabled = settings.FRAUD_ENABLED

    def calculate_risk(self, sender, receiver, amount: Decimal):
        """`sender` / `receiver` are BankAccount rows."""

        if not self.enabled:
            return 0

        risk = 0
        r = cache.redis_client

        # 1. Velocity check.
        #    The old version did get -> +1 -> set, so two simultaneous requests
        #    both read the same count and one increment was lost. INCR is atomic.
        #    SET NX EX creates the key WITH its 60s expiry in one step, so a crash
        #    between "create" and "expire" can never leave a counter that lives forever.
        key = f"txn_count:{sender.user_email}"
        r.set(key, 0, ex=60, nx=True)
        count = r.incr(key)

        if count > self.VELOCITY_LIMIT:
            risk += 40

        # 2. Amount anomaly (based on balance)
        # Decimal thresholds: comparing money with floats can be off by a hair.
        if amount > (sender.balance * Decimal("0.5")):
            risk += 30

        # 3. New recipient check. SET NX is atomic "first time we see this pair".
        rec_key = f"recipients:{sender.user_email}:{receiver.user_email}"

        if r.set(rec_key, 1, nx=True):
            risk += 20

        # 4. Large absolute transfer
        if amount > Decimal("100000"):
            risk += 30

        return min(risk, 100)
