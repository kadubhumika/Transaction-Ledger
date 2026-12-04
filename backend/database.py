from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.ext.declarative import declarative_base

from backend.config import settings

# FastAPI runs up to 40 requests at once in its threadpool. If the connection pool
# is SMALLER than that (SQLAlchemy's default is 5 + 10 overflow = 15), threads
# pile up waiting for a connection while the requests that already hold one need
# a thread to finish: everything stalls until the 30 s timeout and fails with 500.
# Keep DB_POOL_SIZE + DB_MAX_OVERFLOW >= 40. (If your database plan allows fewer
# connections, lower the thread count instead; do not shrink the pool.)
engine = create_engine(
    settings.sqlalchemy_url,
    pool_pre_ping=True,
    pool_recycle=1800,
    pool_size=settings.DB_POOL_SIZE,
    max_overflow=settings.DB_MAX_OVERFLOW,
    pool_timeout=30
)

SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine
)

Base = declarative_base()

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
