"""
Database engine & session factory.

Reads DATABASE_URL from the environment (falls back to a local dev default).
Provides both sync and async session makers.
"""

from __future__ import annotations

import os

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

DATABASE_URL: str = os.getenv(
    "DATABASE_URL",
    "postgresql://postgres:postgres@localhost:5432/face_to_pay",
)

def _build_engine():
    """Build a SQLAlchemy engine appropriate for the configured dialect.

    PostgreSQL supports connection-pool tuning options (``pool_size``,
    ``max_overflow``) that SQLite's ``SingletonThreadPool`` rejects.
    We detect the dialect from the URL and only pass PG-specific kwargs
    when they are applicable.
    """
    kwargs = {
        "echo": bool(os.getenv("SQL_ECHO")),  # set SQL_ECHO=1 for query logging
    }
    # Pool tuning is only valid for server-based databases (not SQLite).
    if not DATABASE_URL.startswith("sqlite"):
        kwargs["pool_size"] = 10
        kwargs["max_overflow"] = 20
        kwargs["pool_pre_ping"] = True  # auto-reconnect stale connections
    else:
        kwargs["connect_args"] = {"check_same_thread": False}

    return create_engine(DATABASE_URL, **kwargs)


engine = _build_engine()

SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def get_db():
    """FastAPI-style dependency that yields a session and auto-closes."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
