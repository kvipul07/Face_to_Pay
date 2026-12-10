"""
Database engine & session factory.

Loads environment variables from the project-root ``.env`` file (without
overwriting already-exported variables) and connects to Neon / PostgreSQL.
Prefers ``DATABASE_URL_POOLED`` for runtime queries when available, while
keeping ``DIRECT_DATABASE_URL`` (``DATABASE_URL``) for DDL / migrations.
"""

from __future__ import annotations

import os
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


def _load_dotenv() -> None:
    """Load key=value pairs from project-root ``.env`` into ``os.environ``."""
    env_path = Path(__file__).resolve().parent.parent / ".env"
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
            val = val[1:-1]
        if key:
            os.environ.setdefault(key, val)


def _normalize_dsn(dsn: str) -> str:
    if dsn.startswith("postgres://"):
        dsn = "postgresql://" + dsn[len("postgres://"):]
    if dsn.startswith("postgresql://"):
        try:
            import psycopg  # noqa: F401
        except ImportError:
            dsn = "postgresql+psycopg2://" + dsn[len("postgresql://"):]
    return dsn


_load_dotenv()

_env_direct = os.getenv("DATABASE_URL", "").strip()
_env_pooled = os.getenv("DATABASE_URL_POOLED", "").strip()

if _env_direct.startswith("sqlite"):
    # Explicit SQLite override (e.g. unit tests in conftest.py)
    DATABASE_URL: str = _env_direct
    DIRECT_DATABASE_URL: str = _env_direct
else:
    raw_runtime = _env_pooled or _env_direct
    raw_direct = _env_direct or _env_pooled
    if not raw_runtime:
        raise RuntimeError(
            "DATABASE_URL or DATABASE_URL_POOLED must be configured in .env or environment."
        )
    DATABASE_URL = _normalize_dsn(raw_runtime)
    DIRECT_DATABASE_URL = _normalize_dsn(raw_direct)


def _build_engine():
    """Build a SQLAlchemy engine appropriate for the configured dialect."""
    kwargs = {
        "echo": bool(os.getenv("SQL_ECHO")),  # set SQL_ECHO=1 for query logging
    }
    if not DATABASE_URL.startswith("sqlite"):
        kwargs["pool_size"] = 5
        kwargs["max_overflow"] = 10
        kwargs["pool_pre_ping"] = True   # auto-recover suspended Neon connections
        kwargs["pool_recycle"] = 300     # recycle before Neon idle timeout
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
