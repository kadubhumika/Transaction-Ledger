from sqlalchemy.orm import Session
from backend.models import User
from backend.bank_account_models import BankAccount  # Imported bank account model
from backend.redis_cache import RedisCache

cache = RedisCache()


class SearchService:

    def search_user(self, query: str, db: Session):

        cache_key = f"search:v2:{query.lower()}"

        cached_users = cache.get_cache(cache_key)

        if cached_users:
            return {
                "source": "redis cache",
                "users": cached_users
            }

        users = db.query(User).filter(
            User.name.ilike(f"%{query}%") |
            User.email.ilike(f"%{query}%")
        ).limit(20).all()

        result = []

        for user in users:
            account = db.query(BankAccount).filter(
                BankAccount.user_email == user.email,
                BankAccount.is_active == True
            ).first()

            result.append({
                "name": user.name,
                "email": user.email,
                "bank_name": account.bank_name if account else "N/A"
            })
        cache.save_cache(cache_key, result)

        return {
            "source": "postgres",
            "users": result
        }
