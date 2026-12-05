"""
Face-to-Pay · Transaction Risk Engine
======================================

Evaluates peer-to-peer transaction requests **before** ledger execution and
decides whether to allow, flag, or block them based on three configurable
fraud-detection rules.

Usage (FastAPI integration)
---------------------------
    engine = TransactionRiskEngine()

    is_allowed, reasons, score = engine.evaluate_transaction(
        sender_id=str(sender_id),
        receiver_id=str(receiver_id),
        amount=float(amount),
        db=db,
    )
    if not is_allowed:
        raise HTTPException(status_code=422, detail=reasons)

Design decisions
----------------
- All rule thresholds are configurable via the ``RiskConfig`` dataclass so
  they can be tuned or overridden in tests without monkey-patching.
- ``evaluate_transaction`` is **read-only** with respect to the ledger; it
  queries existing rows but never writes them.  Writing happens exclusively
  through ``log_audit_event`` / ``log_transaction_attempt``.
- The risk score is a weighted combination of activated rule scores (0.0–1.0)
  clamped to [0, 1].  Caller decides what threshold constitutes "block".
- All DB queries are time-boxed using ``datetime.now(tz=timezone.utc)`` so the
  engine is compatible with any timezone-aware ``TIMESTAMPTZ`` column.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.models import AuditEvent, Transaction, TxnStatus, Wallet, WalletStatus

logger = logging.getLogger(__name__)


# ────────────────────────────────────────────────────────────
# Configuration
# ────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class RiskConfig:
    """Tuneable thresholds for every fraud rule.

    Parameters
    ----------
    duplicate_window_seconds:
        Any two transfers from the same sender to the same receiver for the
        same amount within this window are treated as duplicates.
    velocity_window_seconds:
        Rolling window used to count the sender's recent transfers.
    velocity_max_transfers:
        Maximum number of completed or pending transfers allowed within
        ``velocity_window_seconds`` before the rule fires.
    large_amount_balance_ratio:
        A single transfer is flagged when
        ``amount / sender_balance > large_amount_balance_ratio``.
    block_on_duplicate:
        If ``True``, duplicate transfers are **blocked** (is_allowed=False).
        If ``False``, they are only flagged (is_allowed=True, score raised).
    block_on_velocity:
        As above, but for the velocity rule.

    Score weights
    -------------
    Each rule contributes a *partial* score when it fires.  The final score
    is the weighted sum clamped to [0.0, 1.0].

    ``duplicate_score``    – score contribution when duplicate rule fires.
    ``velocity_score``     – score contribution when velocity rule fires.
    ``large_amount_score`` – score contribution when amount rule fires.
    """

    # ── windows ──────────────────────────────────────────────
    duplicate_window_seconds: int = 60
    velocity_window_seconds: int = 120
    velocity_max_transfers: int = 3

    # ── amount threshold ──────────────────────────────────────
    large_amount_balance_ratio: float = 0.80

    # ── block vs flag ─────────────────────────────────────────
    block_on_duplicate: bool = True
    block_on_velocity: bool = False   # flag only by default; operator can tighten

    # ── score weights ─────────────────────────────────────────
    duplicate_score: float = 1.0      # block-level: full score
    velocity_score: float = 0.60
    large_amount_score: float = 0.40


# ────────────────────────────────────────────────────────────
# Result container
# ────────────────────────────────────────────────────────────

@dataclass
class RiskResult:
    """Full evaluation outcome for a single transaction attempt."""

    is_allowed: bool
    reasons: List[str] = field(default_factory=list)
    risk_score: float = 0.0

    # Which rules fired (useful for structured audit logging)
    duplicate_fired: bool = False
    velocity_fired: bool = False
    large_amount_fired: bool = False

    def to_tuple(self) -> Tuple[bool, List[str], float]:
        """Return the canonical ``(is_allowed, reasons, risk_score)`` tuple."""
        return self.is_allowed, list(self.reasons), round(self.risk_score, 4)


# ────────────────────────────────────────────────────────────
# Engine
# ────────────────────────────────────────────────────────────

class TransactionRiskEngine:
    """Stateless fraud-detection engine for simulated peer-to-peer payments.

    The engine executes three sequential rule checks and aggregates their
    results into a single ``RiskResult``.  Rules are evaluated even when an
    earlier rule would block the transaction so that audit events capture the
    *full* risk picture for the analyst.

    Parameters
    ----------
    config : RiskConfig, optional
        Override any default threshold.  Useful in tests.
    """

    def __init__(self, config: Optional[RiskConfig] = None) -> None:
        self.cfg = config or RiskConfig()

    # ════════════════════════════════════════════════════════
    # Public API
    # ════════════════════════════════════════════════════════

    def evaluate_transaction(
        self,
        sender_id: str,
        receiver_id: str,
        amount: float,
        db: Session,
    ) -> Tuple[bool, List[str], float]:
        """Evaluate a pending transfer against all fraud rules.

        This method is **read-only** — it only queries the database and never
        commits or modifies any rows.  Call ``log_audit_event`` separately to
        persist flagged events after evaluation.

        Parameters
        ----------
        sender_id:
            String UUID of the sender (must match ``users.user_id``).
        receiver_id:
            String UUID of the receiver.
        amount:
            Requested transfer amount (positive float).
        db:
            Active SQLAlchemy ``Session`` (injected by FastAPI dependency).

        Returns
        -------
        (is_allowed, reasons, risk_score) : Tuple[bool, List[str], float]
            ``is_allowed``  – ``False`` if any blocking rule fired.
            ``reasons``     – Human-readable list of rule violations.
            ``risk_score``  – Weighted score in [0.0, 1.0]; higher = riskier.

        Raises
        ------
        ValueError
            If ``amount`` ≤ 0 or ``sender_id == receiver_id``.
        """
        if amount <= 0:
            raise ValueError(f"amount must be positive; got {amount}.")
        if sender_id == receiver_id:
            raise ValueError("sender_id and receiver_id must differ.")

        result = RiskResult(is_allowed=True)
        now = datetime.now(tz=timezone.utc)

        # Run all three rules (non-short-circuit so full picture is logged)
        self._check_duplicate(sender_id, receiver_id, amount, now, db, result)
        self._check_velocity(sender_id, now, db, result)
        self._check_large_amount(sender_id, amount, db, result)

        # Clamp score to [0, 1]
        result.risk_score = min(result.risk_score, 1.0)

        logger.info(
            "Risk evaluation: sender=%s receiver=%s amount=%.2f "
            "is_allowed=%s score=%.4f reasons=%s",
            sender_id[:8],
            receiver_id[:8],
            amount,
            result.is_allowed,
            result.risk_score,
            result.reasons,
        )

        return result.to_tuple()

    def log_audit_event(
        self,
        db: Session,
        *,
        actor_id: Optional[str],
        event_type: str,
        outcome: str,
        details: Dict[str, Any],
    ) -> AuditEvent:
        """Persist a risk-related audit event to ``audit_events``.

        This method **commits** the event in its own atomic write so the audit
        trail is preserved even if the calling transaction rolls back.

        Parameters
        ----------
        db:
            Active SQLAlchemy session.
        actor_id:
            String UUID of the user involved (or ``None`` for anonymous events).
        event_type:
            Dot-namespaced event name, e.g. ``"risk.duplicate"``,
            ``"risk.velocity"``, ``"risk.large_amount"``.
        outcome:
            Short machine-readable outcome, e.g. ``"blocked"``, ``"flagged"``,
            ``"allowed"``.
        details:
            Arbitrary JSON-serialisable dict added to the ``JSONB`` column.

        Returns
        -------
        AuditEvent
            The persisted ORM object (with ``event_id`` populated).
        """
        actor_uuid: Optional[uuid.UUID] = None
        if actor_id:
            try:
                actor_uuid = uuid.UUID(actor_id)
            except ValueError:
                logger.warning("log_audit_event: invalid actor_id %r — stored as NULL.", actor_id)

        event = AuditEvent(
            actor_id=actor_uuid,
            event_type=event_type,
            outcome=outcome,
            details=details,
        )
        db.add(event)
        try:
            db.commit()
            db.refresh(event)
        except Exception:  # noqa: BLE001
            db.rollback()
            logger.exception("Failed to persist audit event type=%s", event_type)
            raise

        return event

    def log_transaction_attempt(
        self,
        db: Session,
        *,
        sender_id: str,
        receiver_id: str,
        amount: float,
        is_allowed: bool,
        reasons: List[str],
        risk_score: float,
        idempotency_key: Optional[str] = None,
    ) -> AuditEvent:
        """Convenience wrapper that logs a full transaction risk evaluation.

        Call this once per ``evaluate_transaction`` invocation regardless of
        the outcome.  The ``details`` dict is structured for easy JSONB queries.

        Parameters
        ----------
        db, sender_id, receiver_id, amount, is_allowed, reasons, risk_score:
            Directly from ``evaluate_transaction`` output.
        idempotency_key:
            Optional client-supplied key for correlation.

        Returns
        -------
        AuditEvent
            The persisted audit event.
        """
        outcome = "blocked" if not is_allowed else ("flagged" if reasons else "allowed")
        return self.log_audit_event(
            db,
            actor_id=sender_id,
            event_type="risk.evaluate",
            outcome=outcome,
            details={
                "sender_id": sender_id,
                "receiver_id": receiver_id,
                "amount": str(amount),
                "is_allowed": is_allowed,
                "risk_score": risk_score,
                "reasons": reasons,
                "idempotency_key": idempotency_key,
            },
        )

    # ════════════════════════════════════════════════════════
    # Private rule implementations
    # ════════════════════════════════════════════════════════

    # ── Rule 1: Duplicate check ───────────────────────────────────────────────

    def _check_duplicate(
        self,
        sender_id: str,
        receiver_id: str,
        amount: float,
        now: datetime,
        db: Session,
        result: RiskResult,
    ) -> None:
        """Block / flag identical transfer attempts within the duplicate window.

        A transfer is considered a *duplicate* if a completed or pending
        transaction with the same ``sender_id``, ``receiver_id``, and
        ``amount`` already exists within ``duplicate_window_seconds`` seconds.

        The comparison uses the ``Decimal``-safe approach: ``amount`` is
        converted to ``Decimal("%.2f")`` before comparison so floating-point
        representation drift does not produce false negatives.
        """
        window_start = now - timedelta(seconds=self.cfg.duplicate_window_seconds)
        amount_dec = Decimal(f"{amount:.2f}")

        try:
            sender_uuid = uuid.UUID(sender_id)
            receiver_uuid = uuid.UUID(receiver_id)
        except ValueError:
            # Malformed UUIDs → cannot match anything; skip rule
            return

        stmt = (
            select(Transaction)
            .where(
                Transaction.sender_id == sender_uuid,
                Transaction.receiver_id == receiver_uuid,
                Transaction.amount == amount_dec,
                Transaction.status.in_([TxnStatus.PENDING, TxnStatus.COMPLETED]),
                Transaction.created_at >= window_start,
            )
            .limit(1)
        )
        duplicate_txn: Optional[Transaction] = db.execute(stmt).scalar_one_or_none()

        if duplicate_txn is not None:
            age_seconds = (now - duplicate_txn.created_at.replace(tzinfo=timezone.utc)).total_seconds()
            reason = (
                f"DUPLICATE: identical transfer of {amount:.2f} from {sender_id[:8]}… "
                f"to {receiver_id[:8]}… already exists (txn={str(duplicate_txn.txn_id)[:8]}…, "
                f"age={age_seconds:.0f}s, window={self.cfg.duplicate_window_seconds}s)."
            )
            result.reasons.append(reason)
            result.duplicate_fired = True
            result.risk_score += self.cfg.duplicate_score

            if self.cfg.block_on_duplicate:
                result.is_allowed = False

            logger.warning("DUPLICATE rule fired: %s", reason)

    # ── Rule 2: Rapid velocity check ─────────────────────────────────────────

    def _check_velocity(
        self,
        sender_id: str,
        now: datetime,
        db: Session,
        result: RiskResult,
    ) -> None:
        """Flag / block senders who exceed the per-window transfer count.

        Counts all non-failed transactions initiated by ``sender_id`` within
        the ``velocity_window_seconds`` rolling window.  ``FAILED`` transactions
        are excluded because a failed transfer attempt should not be counted
        against the sender (e.g. rejected by risk engine on a previous attempt).
        """
        window_start = now - timedelta(seconds=self.cfg.velocity_window_seconds)

        try:
            sender_uuid = uuid.UUID(sender_id)
        except ValueError:
            return

        stmt = (
            select(func.count())
            .select_from(Transaction)
            .where(
                Transaction.sender_id == sender_uuid,
                Transaction.status.in_([TxnStatus.PENDING, TxnStatus.COMPLETED]),
                Transaction.created_at >= window_start,
            )
        )
        transfer_count: int = db.execute(stmt).scalar_one()

        if transfer_count > self.cfg.velocity_max_transfers:
            reason = (
                f"VELOCITY: sender {sender_id[:8]}… made {transfer_count} transfers "
                f"in the last {self.cfg.velocity_window_seconds}s "
                f"(limit={self.cfg.velocity_max_transfers})."
            )
            result.reasons.append(reason)
            result.velocity_fired = True
            result.risk_score += self.cfg.velocity_score

            if self.cfg.block_on_velocity:
                result.is_allowed = False

            logger.warning("VELOCITY rule fired: %s", reason)

    # ── Rule 3: Large amount threshold ────────────────────────────────────────

    def _check_large_amount(
        self,
        sender_id: str,
        amount: float,
        db: Session,
        result: RiskResult,
    ) -> None:
        """Flag transfers that exceed a configurable fraction of wallet balance.

        Only fires when the sender's wallet is in ACTIVE status and has a
        positive balance.  A wallet with zero balance is a separate validation
        concern (handled by the transfer endpoint's balance check).

        The rule is advisory (flag only) by design — it raises the risk score
        but does not set ``is_allowed=False``.  Operators can tighten this by
        adding a ``block_on_large_amount`` config field.
        """
        try:
            sender_uuid = uuid.UUID(sender_id)
        except ValueError:
            return

        stmt = (
            select(Wallet.demo_balance)
            .where(
                Wallet.user_id == sender_uuid,
                Wallet.status == WalletStatus.ACTIVE,
            )
        )
        balance: Optional[Decimal] = db.execute(stmt).scalar_one_or_none()

        if balance is None or balance <= 0:
            # No active wallet or zero balance — skip (endpoint will handle)
            return

        ratio = float(Decimal(f"{amount:.2f}") / balance)

        if ratio > self.cfg.large_amount_balance_ratio:
            reason = (
                f"LARGE_AMOUNT: transfer of {amount:.2f} is {ratio * 100:.1f}% "
                f"of sender {sender_id[:8]}…'s balance ({float(balance):.2f}); "
                f"threshold={self.cfg.large_amount_balance_ratio * 100:.0f}%."
            )
            result.reasons.append(reason)
            result.large_amount_fired = True
            result.risk_score += self.cfg.large_amount_score

            # large_amount is advisory-only; does NOT set is_allowed=False
            logger.warning("LARGE_AMOUNT rule fired: %s", reason)


# ────────────────────────────────────────────────────────────
# Module-level singleton (mirrors face_pipeline pattern)
# ────────────────────────────────────────────────────────────

_default_engine: Optional[TransactionRiskEngine] = None


def get_risk_engine(config: Optional[RiskConfig] = None) -> TransactionRiskEngine:
    """Return (or lazily create) a module-level singleton risk engine.

    Usage in FastAPI (dependency injection)::

        from backend.risk_engine import get_risk_engine

        @app.post("/api/v1/wallet/transfer")
        def transfer(body: TransferRequest, db: Session = Depends(get_db)):
            engine = get_risk_engine()
            is_allowed, reasons, score = engine.evaluate_transaction(
                sender_id=str(body.sender_id),
                receiver_id=str(body.receiver_id),
                amount=float(body.amount),
                db=db,
            )
            engine.log_transaction_attempt(
                db,
                sender_id=str(body.sender_id),
                receiver_id=str(body.receiver_id),
                amount=float(body.amount),
                is_allowed=is_allowed,
                reasons=reasons,
                risk_score=score,
                idempotency_key=body.idempotency_key,
            )
            if not is_allowed:
                raise HTTPException(status_code=422, detail={"reasons": reasons, "risk_score": score})
            # … continue with ledger execution
    """
    global _default_engine
    if _default_engine is None:
        _default_engine = TransactionRiskEngine(config=config)
    return _default_engine

