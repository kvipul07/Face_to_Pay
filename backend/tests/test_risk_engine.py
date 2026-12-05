"""
Unit & integration tests for TransactionRiskEngine.

Test strategy
-------------
- All tests use an in-memory SQLite database via the shared conftest.py
  fixture so no PostgreSQL instance is required.
- Transactions are seeded directly into the DB via ORM inserts to control
  timing (``created_at`` is set explicitly for window-boundary tests).
- The risk engine is instantiated fresh per-test with custom ``RiskConfig``
  values to avoid cross-test state contamination.

Run:
    pytest backend/tests/test_risk_engine.py -v
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Generator

import pytest
from sqlalchemy.orm import Session

from backend.models import (
    AuditEvent,
    ConsentRecord,
    Transaction,
    TxnStatus,
    User,
    UserStatus,
    Wallet,
    WalletStatus,
)
from backend.risk_engine import RiskConfig, TransactionRiskEngine
from backend.tests.conftest import _TestSession


# ────────────────────────────────────────────────────────────
# Fixtures
# ────────────────────────────────────────────────────────────

@pytest.fixture()
def db() -> Generator[Session, None, None]:
    """Yield a test session; rollback + close after each test."""
    session = _TestSession()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


@pytest.fixture()
def engine_default() -> TransactionRiskEngine:
    """Engine with default RiskConfig."""
    return TransactionRiskEngine()


@pytest.fixture()
def engine_strict() -> TransactionRiskEngine:
    """Engine with tight thresholds and blocking on all rules."""
    return TransactionRiskEngine(
        config=RiskConfig(
            duplicate_window_seconds=60,
            velocity_window_seconds=120,
            velocity_max_transfers=2,
            large_amount_balance_ratio=0.50,
            block_on_duplicate=True,
            block_on_velocity=True,
            duplicate_score=1.0,
            velocity_score=0.60,
            large_amount_score=0.40,
        )
    )


# ── DB seeding helpers ───────────────────────────────────────

def _create_user(db: Session, balance: Decimal = Decimal("1000.00")) -> User:
    user = User(user_id=uuid.uuid4(), display_name="Test User", status=UserStatus.ACTIVE)
    db.add(user)
    db.flush()

    wallet = Wallet(
        user_id=user.user_id,
        demo_balance=balance,
        status=WalletStatus.ACTIVE,
    )
    db.add(wallet)
    db.commit()
    return user


def _seed_transaction(
    db: Session,
    sender_id: uuid.UUID,
    receiver_id: uuid.UUID,
    amount: Decimal,
    status: TxnStatus = TxnStatus.COMPLETED,
    created_at: datetime | None = None,
) -> Transaction:
    """Insert a transaction with an explicit ``created_at`` timestamp."""
    if created_at is None:
        created_at = datetime.now(tz=timezone.utc)

    txn = Transaction(
        txn_id=uuid.uuid4(),
        sender_id=sender_id,
        receiver_id=receiver_id,
        amount=amount,
        idempotency_key=str(uuid.uuid4()),
        status=status,
    )
    db.add(txn)
    db.flush()

    # Override the auto-populated created_at via raw UPDATE so window tests work
    from sqlalchemy import update
    db.execute(
        update(Transaction)
        .where(Transaction.txn_id == txn.txn_id)
        .values(created_at=created_at)
    )
    db.commit()
    db.refresh(txn)
    return txn


# ════════════════════════════════════════════════════════════
# Tests: evaluate_transaction — input validation
# ════════════════════════════════════════════════════════════

class TestInputValidation:
    def test_negative_amount_raises(self, engine_default, db):
        sender = _create_user(db)
        receiver = _create_user(db)
        with pytest.raises(ValueError, match="positive"):
            engine_default.evaluate_transaction(
                str(sender.user_id), str(receiver.user_id), -10.0, db
            )

    def test_zero_amount_raises(self, engine_default, db):
        sender = _create_user(db)
        receiver = _create_user(db)
        with pytest.raises(ValueError, match="positive"):
            engine_default.evaluate_transaction(
                str(sender.user_id), str(receiver.user_id), 0.0, db
            )

    def test_same_sender_receiver_raises(self, engine_default, db):
        sender = _create_user(db)
        with pytest.raises(ValueError, match="differ"):
            engine_default.evaluate_transaction(
                str(sender.user_id), str(sender.user_id), 50.0, db
            )

    def test_clean_transaction_allowed_zero_score(self, engine_default, db):
        sender = _create_user(db)
        receiver = _create_user(db)
        is_allowed, reasons, score = engine_default.evaluate_transaction(
            str(sender.user_id), str(receiver.user_id), 50.0, db
        )
        assert is_allowed is True
        assert reasons == []
        assert score == 0.0


# ════════════════════════════════════════════════════════════
# Tests: Rule 1 — Duplicate check
# ════════════════════════════════════════════════════════════

class TestDuplicateRule:
    def test_duplicate_within_window_blocked(self, db):
        engine = TransactionRiskEngine(RiskConfig(block_on_duplicate=True))
        sender = _create_user(db)
        receiver = _create_user(db)

        # Seed an identical transaction 30s ago (within 60s window)
        _seed_transaction(
            db,
            sender.user_id,
            receiver.user_id,
            Decimal("100.00"),
            created_at=datetime.now(tz=timezone.utc) - timedelta(seconds=30),
        )

        is_allowed, reasons, score = engine.evaluate_transaction(
            str(sender.user_id), str(receiver.user_id), 100.0, db
        )
        assert is_allowed is False
        assert any("DUPLICATE" in r for r in reasons)
        assert score >= 1.0

    def test_duplicate_outside_window_allowed(self, db):
        engine = TransactionRiskEngine(RiskConfig(block_on_duplicate=True))
        sender = _create_user(db)
        receiver = _create_user(db)

        # Seed an identical transaction 90s ago (outside 60s window)
        _seed_transaction(
            db,
            sender.user_id,
            receiver.user_id,
            Decimal("100.00"),
            created_at=datetime.now(tz=timezone.utc) - timedelta(seconds=90),
        )

        is_allowed, reasons, score = engine.evaluate_transaction(
            str(sender.user_id), str(receiver.user_id), 100.0, db
        )
        assert is_allowed is True
        assert not any("DUPLICATE" in r for r in reasons)

    def test_duplicate_different_amount_not_flagged(self, db):
        engine = TransactionRiskEngine(RiskConfig(block_on_duplicate=True))
        sender = _create_user(db)
        receiver = _create_user(db)

        _seed_transaction(
            db, sender.user_id, receiver.user_id, Decimal("100.00"),
            created_at=datetime.now(tz=timezone.utc) - timedelta(seconds=10),
        )

        is_allowed, reasons, score = engine.evaluate_transaction(
            str(sender.user_id), str(receiver.user_id), 99.99, db  # different amount
        )
        assert is_allowed is True
        assert not any("DUPLICATE" in r for r in reasons)

    def test_duplicate_different_receiver_not_flagged(self, db):
        engine = TransactionRiskEngine(RiskConfig(block_on_duplicate=True))
        sender = _create_user(db)
        receiver_a = _create_user(db)
        receiver_b = _create_user(db)

        _seed_transaction(
            db, sender.user_id, receiver_a.user_id, Decimal("50.00"),
            created_at=datetime.now(tz=timezone.utc) - timedelta(seconds=5),
        )

        is_allowed, reasons, score = engine.evaluate_transaction(
            str(sender.user_id), str(receiver_b.user_id), 50.0, db
        )
        assert is_allowed is True

    def test_duplicate_flag_only_when_block_disabled(self, db):
        engine = TransactionRiskEngine(RiskConfig(block_on_duplicate=False))
        sender = _create_user(db)
        receiver = _create_user(db)

        _seed_transaction(
            db, sender.user_id, receiver.user_id, Decimal("75.00"),
            created_at=datetime.now(tz=timezone.utc) - timedelta(seconds=5),
        )

        is_allowed, reasons, score = engine.evaluate_transaction(
            str(sender.user_id), str(receiver.user_id), 75.0, db
        )
        # Flagged (reason present, score > 0) but NOT blocked
        assert is_allowed is True
        assert any("DUPLICATE" in r for r in reasons)
        assert score > 0

    def test_failed_transaction_not_counted_as_duplicate(self, db):
        """FAILED status txns must not trigger the duplicate rule."""
        engine = TransactionRiskEngine(RiskConfig(block_on_duplicate=True))
        sender = _create_user(db)
        receiver = _create_user(db)

        _seed_transaction(
            db, sender.user_id, receiver.user_id, Decimal("200.00"),
            status=TxnStatus.FAILED,
            created_at=datetime.now(tz=timezone.utc) - timedelta(seconds=10),
        )

        is_allowed, reasons, score = engine.evaluate_transaction(
            str(sender.user_id), str(receiver.user_id), 200.0, db
        )
        assert is_allowed is True
        assert not any("DUPLICATE" in r for r in reasons)


# ════════════════════════════════════════════════════════════
# Tests: Rule 2 — Velocity check
# ════════════════════════════════════════════════════════════

class TestVelocityRule:
    def test_velocity_exceeded_flagged(self, db):
        """4 transfers in 2 min window exceeds the default limit of 3."""
        engine = TransactionRiskEngine(
            RiskConfig(velocity_max_transfers=3, block_on_velocity=False)
        )
        sender = _create_user(db)
        receiver = _create_user(db)
        now = datetime.now(tz=timezone.utc)

        for i in range(4):
            _seed_transaction(
                db, sender.user_id, receiver.user_id, Decimal("10.00"),
                created_at=now - timedelta(seconds=30 * i),
            )

        is_allowed, reasons, score = engine.evaluate_transaction(
            str(sender.user_id), str(receiver.user_id), 5.0, db
        )
        assert any("VELOCITY" in r for r in reasons)
        assert score >= 0.60  # velocity_score weight

    def test_velocity_exceeded_blocked_in_strict_mode(self, db):
        engine = TransactionRiskEngine(
            RiskConfig(velocity_max_transfers=2, block_on_velocity=True)
        )
        sender = _create_user(db)
        receiver = _create_user(db)
        now = datetime.now(tz=timezone.utc)

        for i in range(3):
            _seed_transaction(
                db, sender.user_id, receiver.user_id, Decimal("5.00"),
                created_at=now - timedelta(seconds=20 * i),
            )

        is_allowed, reasons, score = engine.evaluate_transaction(
            str(sender.user_id), str(receiver.user_id), 5.0, db
        )
        assert is_allowed is False
        assert any("VELOCITY" in r for r in reasons)

    def test_velocity_within_limit_allowed(self, db):
        engine = TransactionRiskEngine(RiskConfig(velocity_max_transfers=3))
        sender = _create_user(db)
        receiver = _create_user(db)
        now = datetime.now(tz=timezone.utc)

        for i in range(3):  # exactly at limit — not exceeded
            _seed_transaction(
                db, sender.user_id, receiver.user_id, Decimal("5.00"),
                created_at=now - timedelta(seconds=20 * i),
            )

        is_allowed, reasons, score = engine.evaluate_transaction(
            str(sender.user_id), str(receiver.user_id), 5.0, db
        )
        assert not any("VELOCITY" in r for r in reasons)

    def test_velocity_outside_window_not_counted(self, db):
        """Transfers older than the window must not count toward velocity."""
        engine = TransactionRiskEngine(
            RiskConfig(velocity_window_seconds=120, velocity_max_transfers=3)
        )
        sender = _create_user(db)
        receiver = _create_user(db)
        now = datetime.now(tz=timezone.utc)

        # 3 transfers older than 2 minutes (outside window)
        for i in range(3):
            _seed_transaction(
                db, sender.user_id, receiver.user_id, Decimal("5.00"),
                created_at=now - timedelta(seconds=200 + i * 10),
            )
        # 1 transfer inside window
        _seed_transaction(
            db, sender.user_id, receiver.user_id, Decimal("5.00"),
            created_at=now - timedelta(seconds=30),
        )

        is_allowed, reasons, score = engine.evaluate_transaction(
            str(sender.user_id), str(receiver.user_id), 5.0, db
        )
        # Only 1 in-window transfer → no velocity breach
        assert not any("VELOCITY" in r for r in reasons)

    def test_failed_transfers_not_counted_in_velocity(self, db):
        """FAILED transactions must not inflate the velocity count."""
        engine = TransactionRiskEngine(
            RiskConfig(velocity_max_transfers=2, block_on_velocity=True)
        )
        sender = _create_user(db)
        receiver = _create_user(db)
        now = datetime.now(tz=timezone.utc)

        for i in range(5):
            _seed_transaction(
                db, sender.user_id, receiver.user_id, Decimal("5.00"),
                status=TxnStatus.FAILED,
                created_at=now - timedelta(seconds=10 * i),
            )

        is_allowed, reasons, score = engine.evaluate_transaction(
            str(sender.user_id), str(receiver.user_id), 5.0, db
        )
        assert not any("VELOCITY" in r for r in reasons)


# ════════════════════════════════════════════════════════════
# Tests: Rule 3 — Large amount threshold
# ════════════════════════════════════════════════════════════

class TestLargeAmountRule:
    def test_above_threshold_flagged(self, db):
        """Transfer > 80% of balance should be flagged (advisory)."""
        engine = TransactionRiskEngine(
            RiskConfig(large_amount_balance_ratio=0.80)
        )
        sender = _create_user(db, balance=Decimal("1000.00"))
        receiver = _create_user(db)

        # 850.00 / 1000.00 = 85% > 80%
        is_allowed, reasons, score = engine.evaluate_transaction(
            str(sender.user_id), str(receiver.user_id), 850.0, db
        )
        assert any("LARGE_AMOUNT" in r for r in reasons)
        assert score >= 0.40  # large_amount_score weight
        # Advisory only — does not block by default
        assert is_allowed is True

    def test_at_threshold_not_flagged(self, db):
        """Transfer exactly at 80% must NOT fire the rule (strict >)."""
        engine = TransactionRiskEngine(
            RiskConfig(large_amount_balance_ratio=0.80)
        )
        sender = _create_user(db, balance=Decimal("1000.00"))
        receiver = _create_user(db)

        is_allowed, reasons, score = engine.evaluate_transaction(
            str(sender.user_id), str(receiver.user_id), 800.0, db  # exactly 80%
        )
        assert not any("LARGE_AMOUNT" in r for r in reasons)

    def test_below_threshold_not_flagged(self, db):
        engine = TransactionRiskEngine(
            RiskConfig(large_amount_balance_ratio=0.80)
        )
        sender = _create_user(db, balance=Decimal("1000.00"))
        receiver = _create_user(db)

        is_allowed, reasons, score = engine.evaluate_transaction(
            str(sender.user_id), str(receiver.user_id), 500.0, db
        )
        assert not any("LARGE_AMOUNT" in r for r in reasons)
        assert score == 0.0

    def test_no_active_wallet_skips_rule(self, db):
        """If sender has no active wallet, the rule must not fire."""
        engine = TransactionRiskEngine(
            RiskConfig(large_amount_balance_ratio=0.50)
        )
        sender = _create_user(db, balance=Decimal("0.00"))
        receiver = _create_user(db)

        is_allowed, reasons, score = engine.evaluate_transaction(
            str(sender.user_id), str(receiver.user_id), 10.0, db
        )
        assert not any("LARGE_AMOUNT" in r for r in reasons)


# ════════════════════════════════════════════════════════════
# Tests: Multi-rule interaction
# ════════════════════════════════════════════════════════════

class TestMultiRuleInteraction:
    def test_all_rules_fire_score_capped_at_1(self, db):
        """When all three rules fire simultaneously the score is clamped to 1."""
        engine = TransactionRiskEngine(
            RiskConfig(
                velocity_max_transfers=1,
                large_amount_balance_ratio=0.10,
                block_on_duplicate=True,
                block_on_velocity=False,
                duplicate_score=1.0,
                velocity_score=0.60,
                large_amount_score=0.40,
            )
        )
        sender = _create_user(db, balance=Decimal("100.00"))
        receiver = _create_user(db)
        now = datetime.now(tz=timezone.utc)

        # Seed a duplicate transaction (within window)
        _seed_transaction(
            db, sender.user_id, receiver.user_id, Decimal("95.00"),
            created_at=now - timedelta(seconds=5),
        )
        # Seed a second so velocity > 1
        _seed_transaction(
            db, sender.user_id, receiver.user_id, Decimal("1.00"),
            created_at=now - timedelta(seconds=10),
        )

        is_allowed, reasons, score = engine.evaluate_transaction(
            str(sender.user_id), str(receiver.user_id), 95.0, db
        )
        # Duplicate blocks; velocity and large-amount still run and are recorded
        assert is_allowed is False
        assert any("DUPLICATE" in r for r in reasons)
        assert any("VELOCITY" in r for r in reasons)
        assert any("LARGE_AMOUNT" in r for r in reasons)
        assert score == 1.0  # clamped from 1.0 + 0.60 + 0.40 = 2.0

    def test_velocity_and_large_amount_both_flag(self, db):
        engine = TransactionRiskEngine(
            RiskConfig(
                velocity_max_transfers=1,
                large_amount_balance_ratio=0.50,
                block_on_velocity=False,
            )
        )
        sender = _create_user(db, balance=Decimal("100.00"))
        receiver = _create_user(db)
        now = datetime.now(tz=timezone.utc)

        for i in range(2):
            _seed_transaction(
                db, sender.user_id, receiver.user_id, Decimal("5.00"),
                created_at=now - timedelta(seconds=10 * i),
            )

        is_allowed, reasons, score = engine.evaluate_transaction(
            str(sender.user_id), str(receiver.user_id), 60.0, db  # 60% of 100
        )
        assert is_allowed is True  # neither blocking rule is active
        assert any("VELOCITY" in r for r in reasons)
        assert any("LARGE_AMOUNT" in r for r in reasons)
        assert score == pytest.approx(0.60 + 0.40)


# ════════════════════════════════════════════════════════════
# Tests: RiskResult.to_tuple
# ════════════════════════════════════════════════════════════

class TestRiskResult:
    def test_to_tuple_returns_correct_types(self, db):
        engine = TransactionRiskEngine()
        sender = _create_user(db)
        receiver = _create_user(db)

        result = engine.evaluate_transaction(
            str(sender.user_id), str(receiver.user_id), 10.0, db
        )
        is_allowed, reasons, score = result
        assert isinstance(is_allowed, bool)
        assert isinstance(reasons, list)
        assert isinstance(score, float)


# ════════════════════════════════════════════════════════════
# Tests: log_audit_event
# ════════════════════════════════════════════════════════════

class TestLogAuditEvent:
    def test_persists_audit_event(self, db):
        engine = TransactionRiskEngine()
        sender = _create_user(db)

        event = engine.log_audit_event(
            db,
            actor_id=str(sender.user_id),
            event_type="risk.test",
            outcome="flagged",
            details={"key": "value", "score": 0.42},
        )
        assert event.event_id is not None
        assert event.event_type == "risk.test"
        assert event.outcome == "flagged"
        assert event.details["score"] == 0.42

    def test_invalid_actor_id_stored_as_null(self, db):
        engine = TransactionRiskEngine()

        event = engine.log_audit_event(
            db,
            actor_id="not-a-uuid",
            event_type="risk.test",
            outcome="allowed",
            details={},
        )
        assert event.actor_id is None

    def test_log_transaction_attempt_outcome_blocked(self, db):
        engine = TransactionRiskEngine()
        sender = _create_user(db)
        receiver = _create_user(db)

        event = engine.log_transaction_attempt(
            db,
            sender_id=str(sender.user_id),
            receiver_id=str(receiver.user_id),
            amount=100.0,
            is_allowed=False,
            reasons=["DUPLICATE: …"],
            risk_score=1.0,
            idempotency_key="test-key-001",
        )
        assert event.outcome == "blocked"
        assert event.details["risk_score"] == 1.0
        assert event.details["idempotency_key"] == "test-key-001"

    def test_log_transaction_attempt_outcome_flagged(self, db):
        engine = TransactionRiskEngine()
        sender = _create_user(db)
        receiver = _create_user(db)

        event = engine.log_transaction_attempt(
            db,
            sender_id=str(sender.user_id),
            receiver_id=str(receiver.user_id),
            amount=50.0,
            is_allowed=True,
            reasons=["LARGE_AMOUNT: …"],
            risk_score=0.40,
        )
        assert event.outcome == "flagged"

    def test_log_transaction_attempt_outcome_allowed(self, db):
        engine = TransactionRiskEngine()
        sender = _create_user(db)
        receiver = _create_user(db)

        event = engine.log_transaction_attempt(
            db,
            sender_id=str(sender.user_id),
            receiver_id=str(receiver.user_id),
            amount=10.0,
            is_allowed=True,
            reasons=[],
            risk_score=0.0,
        )
        assert event.outcome == "allowed"


# ════════════════════════════════════════════════════════════
# Tests: get_risk_engine singleton
# ════════════════════════════════════════════════════════════

class TestSingleton:
    def test_singleton_returns_same_instance(self):
        import backend.risk_engine as re_mod
        re_mod._default_engine = None  # reset between tests
        e1 = re_mod.get_risk_engine()
        e2 = re_mod.get_risk_engine()
        assert e1 is e2

    def test_singleton_with_custom_config(self):
        import backend.risk_engine as re_mod
        re_mod._default_engine = None
        cfg = RiskConfig(velocity_max_transfers=10)
        e = re_mod.get_risk_engine(config=cfg)
        assert e.cfg.velocity_max_transfers == 10
        re_mod._default_engine = None  # clean up

