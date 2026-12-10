"""
Face-to-Pay · SQLAlchemy 2.0 ORM Models
========================================

Declarative-style models using ``Mapped[]`` / ``mapped_column()`` for full
type-checker integration. Mirrors ``V001__face_to_pay_schema.sql`` and
``V002__auth_and_funding.sql``.
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime
from decimal import Decimal
from typing import List, Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    mapped_column,
    relationship,
)
from sqlalchemy.sql import func


class Base(DeclarativeBase):
    """Shared declarative base for all Face-to-Pay models."""
    pass


class UserStatus(str, enum.Enum):
    ACTIVE    = "active"
    SUSPENDED = "suspended"
    DELETED   = "deleted"


class WalletStatus(str, enum.Enum):
    ACTIVE = "active"
    FROZEN = "frozen"
    CLOSED = "closed"


class TxnStatus(str, enum.Enum):
    PENDING   = "pending"
    COMPLETED = "completed"
    FAILED    = "failed"
    FLAGGED   = "flagged"


# ────────────────────────────────────────────────────────────
# 1. USERS
# ────────────────────────────────────────────────────────────

class User(Base):
    """Registered Face-to-Pay participant."""

    __tablename__ = "users"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, unique=True)
    phone_number: Mapped[Optional[str]] = mapped_column(String(32), nullable=True, unique=True)
    password_hash: Mapped[Optional[bytes]] = mapped_column(LargeBinary, nullable=True)
    pin_hash: Mapped[Optional[bytes]] = mapped_column(LargeBinary, nullable=True)
    status: Mapped[UserStatus] = mapped_column(
        Enum(
            UserStatus,
            name="user_status",
            create_type=False,
            values_callable=lambda obj: [e.value for e in obj],
        ),
        nullable=False,
        default=UserStatus.ACTIVE,
        server_default="active",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    consents: Mapped[List[ConsentRecord]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    biometric_template: Mapped[Optional[BiometricTemplate]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
        passive_deletes=True,
        uselist=False,
    )
    wallet: Mapped[Optional[Wallet]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
        passive_deletes=True,
        uselist=False,
    )
    funding_methods: Mapped[List[FundingMethod]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    auth_sessions: Mapped[List[AuthSession]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    sent_transactions: Mapped[List[Transaction]] = relationship(
        foreign_keys="Transaction.sender_id",
        back_populates="sender",
        passive_deletes=True,
    )
    received_transactions: Mapped[List[Transaction]] = relationship(
        foreign_keys="Transaction.receiver_id",
        back_populates="receiver",
        passive_deletes=True,
    )
    audit_events: Mapped[List[AuditEvent]] = relationship(
        back_populates="actor",
        passive_deletes=True,
    )

    def __repr__(self) -> str:
        return f"<User {self.user_id!s:.8}… {self.display_name!r}>"


# ────────────────────────────────────────────────────────────
# 2. CONSENT RECORDS
# ────────────────────────────────────────────────────────────

class ConsentRecord(Base):
    """Immutable consent-grant log; soft-revoked via ``revoked_at``."""

    __tablename__ = "consent_records"
    __table_args__ = (
        Index("idx_consent_user", "user_id"),
        Index("idx_consent_active", "user_id", postgresql_where=text("revoked_at IS NULL")),
    )

    consent_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.user_id", ondelete="CASCADE"),
        nullable=False,
    )
    consent_version: Mapped[str] = mapped_column(String(32), nullable=False)
    granted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    revoked_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    user: Mapped[User] = relationship(back_populates="consents")

    def __repr__(self) -> str:
        state = "revoked" if self.revoked_at else "active"
        return f"<Consent {self.consent_id!s:.8}… v{self.consent_version} [{state}]>"


# ────────────────────────────────────────────────────────────
# 3. BIOMETRIC TEMPLATES
# ────────────────────────────────────────────────────────────

class BiometricTemplate(Base):
    """One encrypted face embedding per user."""

    __tablename__ = "biometric_templates"

    template_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.user_id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    embedding: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    model_version: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    user: Mapped[User] = relationship(back_populates="biometric_template")


# ────────────────────────────────────────────────────────────
# 4. WALLETS
# ────────────────────────────────────────────────────────────

class Wallet(Base):
    """Individual wallet with unsigned balance. One per user."""

    __tablename__ = "wallets"
    __table_args__ = (
        CheckConstraint("demo_balance >= 0", name="ck_wallet_balance_non_negative"),
    )

    wallet_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.user_id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    demo_balance: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
        default=Decimal("0.00"),
        server_default=text("0.00"),
    )
    status: Mapped[WalletStatus] = mapped_column(
        Enum(
            WalletStatus,
            name="wallet_status",
            create_type=False,
            values_callable=lambda obj: [e.value for e in obj],
        ),
        nullable=False,
        default=WalletStatus.ACTIVE,
        server_default="active",
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    user: Mapped[User] = relationship(back_populates="wallet")


# ────────────────────────────────────────────────────────────
# 4b. FUNDING METHODS
# ────────────────────────────────────────────────────────────

class FundingMethod(Base):
    """Linked funding source (UPI, Card, Net Banking) for wallet top-ups."""

    __tablename__ = "funding_methods"
    __table_args__ = (
        Index("idx_funding_methods_user", "user_id"),
    )

    method_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.user_id", ondelete="CASCADE"),
        nullable=False,
    )
    method_type: Mapped[str] = mapped_column(String(32), nullable=False)
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    masked_identifier: Mapped[str] = mapped_column(String(128), nullable=False)
    details_json: Mapped[dict] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    is_default: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    user: Mapped[User] = relationship(back_populates="funding_methods")


# ────────────────────────────────────────────────────────────
# 4c. AUTH SESSIONS
# ────────────────────────────────────────────────────────────

class AuthSession(Base):
    """Issued JWT session records for server-side logout/revocation."""

    __tablename__ = "auth_sessions"
    __table_args__ = (
        Index("idx_auth_sessions_user", "user_id"),
    )

    jti: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.user_id", ondelete="CASCADE"),
        nullable=False,
    )
    revoked_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    user: Mapped[User] = relationship(back_populates="auth_sessions")


# ────────────────────────────────────────────────────────────
# 5. TRANSACTIONS
# ────────────────────────────────────────────────────────────

class Transaction(Base):
    """Immutable payment and funding ledger entry."""

    __tablename__ = "transactions"
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_txn_amount_positive"),
        Index("idx_txn_sender",   "sender_id"),
        Index("idx_txn_receiver", "receiver_id"),
        Index("idx_txn_created",  "created_at"),
    )

    txn_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    sender_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.user_id", ondelete="SET NULL"),
        nullable=True,
    )
    receiver_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.user_id", ondelete="SET NULL"),
        nullable=True,
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    txn_number: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True, unique=True)
    idempotency_key: Mapped[str] = mapped_column(
        String(128),
        nullable=False,
        unique=True,
    )
    txn_type: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="p2p_transfer",
        server_default="p2p_transfer",
    )
    description: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    status: Mapped[TxnStatus] = mapped_column(
        Enum(
            TxnStatus,
            name="txn_status",
            create_type=False,
            values_callable=lambda obj: [e.value for e in obj],
        ),
        nullable=False,
        default=TxnStatus.PENDING,
        server_default="pending",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    sender: Mapped[Optional[User]] = relationship(
        foreign_keys=[sender_id],
        back_populates="sent_transactions",
    )
    receiver: Mapped[Optional[User]] = relationship(
        foreign_keys=[receiver_id],
        back_populates="received_transactions",
    )
    risk_flags: Mapped[List[RiskFlag]] = relationship(
        back_populates="transaction",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


# ────────────────────────────────────────────────────────────
# 6. AUDIT EVENTS
# ────────────────────────────────────────────────────────────

class AuditEvent(Base):
    """Append-only security / compliance event log."""

    __tablename__ = "audit_events"
    __table_args__ = (
        Index("idx_audit_actor",   "actor_id"),
        Index("idx_audit_type",    "event_type"),
        Index("idx_audit_created", "created_at"),
    )

    event_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    actor_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.user_id", ondelete="SET NULL"),
        nullable=True,
    )
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False)
    details: Mapped[dict] = mapped_column(
        JSONB,
        nullable=False,
        server_default=text("'{}'::jsonb"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    actor: Mapped[Optional[User]] = relationship(back_populates="audit_events")


# ────────────────────────────────────────────────────────────
# 7. RISK FLAGS
# ────────────────────────────────────────────────────────────

class RiskFlag(Base):
    """Per-transaction fraud / risk indicator for review."""

    __tablename__ = "risk_flags"
    __table_args__ = (
        CheckConstraint("score >= 0 AND score <= 1", name="ck_risk_score_range"),
        Index("idx_risk_txn", "txn_id"),
        Index(
            "idx_risk_pending",
            "review_status",
            postgresql_where=text("review_status = 'pending'"),
        ),
    )

    flag_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    txn_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("transactions.txn_id", ondelete="CASCADE"),
        nullable=False,
    )
    reason_code: Mapped[str] = mapped_column(String(64), nullable=False)
    score: Mapped[float] = mapped_column(Float, nullable=False)
    review_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="pending",
        server_default="pending",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    transaction: Mapped[Transaction] = relationship(back_populates="risk_flags")


# ────────────────────────────────────────────────────────────
# 8. SECURITY STATE TABLES
# ────────────────────────────────────────────────────────────

class UserPin(Base):
    """Persistent bcrypt-hashed wallet PIN (one per enrolled user)."""

    __tablename__ = "user_pins"

    user_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    pin_hash: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)


class PinLockout(Base):
    """Persistent brute-force lockout state per user."""

    __tablename__ = "pin_lockouts"

    user_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    fail_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    locked_until: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)


class UsedScanNonce(Base):
    """Consumed single-use biometric scan token JTIs."""

    __tablename__ = "used_scan_nonces"

    jti: Mapped[str] = mapped_column(String(64), primary_key=True)
    expires_at: Mapped[float] = mapped_column(Float, nullable=False)
