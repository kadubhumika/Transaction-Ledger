"""Shared test setup.

Phase 1 tests need nothing external. The Phase 2 API tests need PostgreSQL and
Redis (docker-compose up -d) and use a SEPARATE database called rbi_test and
Redis DB 15, so they can never touch your real data.

One-time: docker exec rbi_postgres psql -U postgres -c "CREATE DATABASE rbi_test"
Override with TEST_DATABASE_URL / TEST_REDIS_URL if your ports differ.
"""
import os

# Must happen BEFORE any backend module is imported (core.py reads SECRET_KEY on import).
# Never read the developer's real .env (it may hold real keys or a production URL).
os.environ["ENV_FILE"] = "no-such-file.env"
os.environ["SECRET_KEY"] = "test-only-secret-key-not-used-anywhere-else-0123456789"
os.environ["DATABASE_URL"] = os.getenv(
    "TEST_DATABASE_URL", "postgresql://postgres:2468@localhost:5434/rbi_test")
os.environ["REDIS_URL"] = os.getenv("TEST_REDIS_URL", "redis://localhost:6380/15")

assert os.environ["DATABASE_URL"].split("?")[0].endswith("_test"), \
    "Refusing to run: the test database name must end with _test"
