"""
conftest.py – patches backend.database before any test module imports it.

Approach
--------
- DATABASE_URL is set to SQLite *before* the first import of ``backend.database``.
- We use StaticPool so all sessions share one in-memory SQLite connection.
- Tables are created via the ORM Base.metadata with SQLite-compatible overrides
  for PG-specific server_defaults.
- The ``get_db`` dependency is overridden to yield sessions from the shared pool.
"""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone

# ── Set env vars BEFORE any backend module is first imported ─────────────────
os.environ["DATABASE_URL"] = "sqlite://"
os.environ.setdefault("DEMO_DEFAULT_PIN", "1234")
os.environ.setdefault("BCRYPT_ROUNDS", "4")  # speed up tests; production uses 12

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

# ── Single shared in-memory SQLite connection (StaticPool) ───────────────────
# StaticPool routes ALL sessions to the same underlying connection, so
# tables created by one session are visible to others (unlike the default
# NullPool / per-call connection behaviour of sqlite://).
_SQLITE_ENGINE = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)

_TestSession = sessionmaker(bind=_SQLITE_ENGINE, expire_on_commit=False)


# ── Shared override callable (imported by test modules too) ──────────────────

def _override_get_db():
    db = _TestSession()
    try:
        yield db
    finally:
        db.close()


# ── Create SQLite-compatible tables from ORM Base ────────────────────────────

def _create_sqlite_tables():
    """Create all ORM-mapped tables on the SQLite engine.

    SQLAlchemy generates SQLite-compatible DDL from the ORM models, but
    some columns have PostgreSQL-specific ``server_default`` expressions
    (``gen_random_uuid()``, ``'{}'::jsonb``).  We temporarily remove those
    server_defaults before calling ``create_all``, then restore them.
    """
    from backend.models import Base
    from sqlalchemy import text

    # Collect columns whose server_defaults must be cleared for SQLite
    _PG_SERVER_DEFAULTS = {
        "gen_random_uuid()",
        "'{}'::jsonb",
    }

    patched = []  # (column, original_server_default)
    for table in Base.metadata.tables.values():
        for col in table.columns:
            sd = col.server_default
            if sd is not None:
                sd_str = str(sd.arg) if hasattr(sd, "arg") else ""
                if any(pg_expr in sd_str for pg_expr in _PG_SERVER_DEFAULTS):
                    patched.append((col, sd))
                    col.server_default = None

    try:
        Base.metadata.drop_all(bind=_SQLITE_ENGINE)
        Base.metadata.create_all(bind=_SQLITE_ENGINE)
    finally:
        # Restore original server_defaults so production code is unaffected
        for col, original_sd in patched:
            col.server_default = original_sd


# ── Patch backend to use the SQLite engine ───────────────────────────────────

def pytest_configure(config):
    """Called once at startup; patches backend.database to use SQLite."""
    import backend.database as db_mod
    db_mod.engine = _SQLITE_ENGINE
    db_mod.SessionLocal = _TestSession

    from backend.main import app, get_db
    app.dependency_overrides[get_db] = _override_get_db

    # Pre-set the pipeline singleton so lifespan never tries to load models
    # (InsightFace downloads model files from the internet on first use).
    import backend.face_pipeline as pipeline_mod
    from unittest.mock import MagicMock
    _mock_pipeline = MagicMock()
    _mock_pipeline.is_model_ready = False
    _mock_pipeline.cfg.detection_model = "buffalo_l_mock"
    _mock_pipeline.cfg.match_threshold = 0.65
    pipeline_mod._default_pipeline = _mock_pipeline


@pytest.fixture(autouse=True)
def _setup_tables():
    """Create SQLite-compatible tables before each test; drop after."""
    _create_sqlite_tables()
    yield
    from backend.models import Base
    Base.metadata.drop_all(bind=_SQLITE_ENGINE)
