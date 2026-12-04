import json

from backend.redis_client import redis_client


class RedisCache:

    def __init__(self):
        # One shared connection pool, configured in exactly one place (config.py).
        self.redis_client = redis_client

    def save_balance(self, email, balance):
        # Redis stores text; it cannot take a Decimal. str(Decimal) is exact ("989.50").
        self.redis_client.set(f"balance:{email}", str(balance))

    def get_balance(self, email):
        return self.redis_client.get(f"balance:{email}")

    def save_cache(self, key, data):
        self.redis_client.set(key, json.dumps(data), ex=300)

    def set_cache(self, key, value):
        self.redis_client.set(key, json.dumps(value))

    def get_cache(self, key):
        data = self.redis_client.get(key)
        if data:
            return json.loads(data)
        return None

    def delete_cache(self, key):
        return self.redis_client.delete(key)
