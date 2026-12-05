"""
Face-to-Pay · Pydantic v2 Schemas
==================================

Request / Response models for every API endpoint.

Design decisions
----------------
- All UUIDs are typed as ``uuid.UUID`` and serialised to strings by FastAPI.
- Monetary amounts use ``Decimal`` with 2 d.p. validation to avoid float rounding.
- ``masked_id`` is derived at response-build time, never stored.
- Error responses follow RFC 7807 (Problem Details) naming conventions.
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


# ────────────────────────────────────────────────────────────
# Shared / Common
# ────────────────────────────────────────────────────────────

class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    version: str


class ProblemDetail(BaseModel):
    """RFC 7807-style error envelope returned on 4xx / 5xx."""

    model_config = ConfigDict(populate_by_name=True)

    type: str = Field(
        default="about:blank",
        description="URI that identifies the error type.",
    )
    title: str = Field(description="Human-readable summary of the problem.")
    status: int = Field(description="HTTP status code.")
    detail: str = Field(description="Specific explanation for this occurrence.")
    reason_code: Optional[str] = Field(
        default=None,
        description="Machine-readable reason code (e.g. LOW_CONFIDENCE, NO_FACE).",
    )


# ────────────────────────────────────────────────────────────
# 1. POST /api/v1/auth/enroll
# ────────────────────────────────────────────────────────────

class EnrollRequest(BaseModel):
    """
    Form-data fields for enrolment.

    The image file is passed separately as an ``UploadFile``; this model
    captures the accompanying text fields.
    """

    display_name: str = Field(
        ...,
        min_length=2,
        max_length=120,
        description="Human-readable name shown in the UI.",
        examples=["Alice Sharma"],
    )
    consent_given: bool = Field(
        ...,
        description=(
            "Must be ``true``; enrolment is refused if the user has not "
            "explicitly confirmed biometric-data consent."
        ),
    )

    @field_validator("consent_given")
    @classmethod
    def consent_must_be_true(cls, v: bool) -> bool:
        if not v:
            raise ValueError(
                "Explicit consent is required to enrol biometric data. "
                "Set consent_given=true to proceed."
            )
        return v

    @field_validator("display_name")
    @classmethod
    def name_no_control_chars(cls, v: str) -> str:
        if re.search(r"[\x00-\x1f\x7f]", v):
            raise ValueError("display_name contains invalid control characters.")
        return v.strip()


class EnrollResponse(BaseModel):
    """Successful enrolment confirmation."""

    user_id: uuid.UUID = Field(description="Newly created user identifier.")
    display_name: str
    masked_id: Optional[str] = Field(default=None, description="Privacy-safe truncated ID.")
    wallet_id: uuid.UUID = Field(description="Initialised demo-wallet identifier.")
    initial_balance: Decimal = Field(
        description="Starting demo-wallet balance (1 000.00 credits).",
    )
    consent_id: uuid.UUID = Field(description="Consent record identifier for audit trail.")
    message: str = Field(default="Enrolment successful.")


class VerifyPinRequest(BaseModel):
    """Verify a user's PIN to unlock their payer session in the UI."""

    user_id: uuid.UUID
    auth_pin: str = Field(min_length=4, max_length=8, pattern=r"^\d{4,8}$")


class VerifyPinResponse(BaseModel):
    """Confirmation that the payer PIN is valid."""

    verified: bool
    user_id: uuid.UUID
    display_name: str
    masked_id: str
    demo_balance: Decimal


# ────────────────────────────────────────────────────────────
# 2. POST /api/v1/biometrics/identify
# ────────────────────────────────────────────────────────────

class IdentifyResponse(BaseModel):
    """Candidate returned when a live face matches an enrolled template."""

    user_id: uuid.UUID
    display_name: str
    masked_id: str = Field(
        description=(
            "Privacy-safe display identifier: first 8 chars of the UUID "
            "plus '…' (e.g. '3f7a1b2c…')."
        ),
    )
    confidence: float = Field(
        ge=0.0,
        le=1.0,
        description="Cosine-similarity score between query and stored template.",
    )
    liveness_verified: bool = Field(default=True)
    scan_token: Optional[str] = Field(
        default=None,
        description="Single-use HMAC-signed token binding this scan to a transfer.",
    )


# ────────────────────────────────────────────────────────────
# 3. POST /api/v1/wallet/transfer
# ────────────────────────────────────────────────────────────

_IDEMPOTENCY_KEY_RE = re.compile(r"^[A-Za-z0-9\-_]{8,128}$")


class TransferRequest(BaseModel):
    """Atomic transfer between two demo wallets."""

    sender_id: uuid.UUID = Field(description="UUID of the paying user.")
    receiver_id: uuid.UUID = Field(description="UUID of the receiving user.")
    amount: Decimal = Field(
        gt=Decimal("0"),
        max_digits=12,
        decimal_places=2,
        description="Amount to transfer (must be positive, max 2 d.p.).",
        examples=[Decimal("49.99")],
    )
    auth_pin: str = Field(
        min_length=4,
        max_length=8,
        pattern=r"^\d{4,8}$",
        description="Sender's numeric demo PIN (4–8 digits).",
    )
    idempotency_key: str = Field(
        min_length=8,
        max_length=128,
        description=(
            "Client-generated unique key (UUID4 or similar) that prevents "
            "duplicate charges on network retries."
        ),
    )
    scan_token: Optional[str] = Field(
        default=None,
        description="Optional single-use HMAC-signed token issued by /biometrics/identify.",
    )

    @model_validator(mode="after")
    def sender_receiver_differ(self) -> "TransferRequest":
        if self.sender_id == self.receiver_id:
            raise ValueError("sender_id and receiver_id must be different.")
        return self

    @field_validator("idempotency_key")
    @classmethod
    def key_format(cls, v: str) -> str:
        if not _IDEMPOTENCY_KEY_RE.match(v):
            raise ValueError(
                "idempotency_key must be 8–128 alphanumeric / dash / underscore characters."
            )
        return v


class TransferResponse(BaseModel):
    """Successful transfer confirmation."""

    txn_id: uuid.UUID = Field(description="Unique transaction identifier.")
    sender_id: uuid.UUID
    receiver_id: uuid.UUID
    amount: Decimal
    sender_balance_after: Decimal = Field(
        description="Sender's remaining demo-wallet balance after transfer.",
    )
    status: str = Field(description="Transaction status (always 'completed' on success).")
    idempotency_key: str
    message: str = Field(default="Transfer completed successfully.")
    idempotent_replay: bool = Field(
        default=False,
        description="True when this is a replayed idempotent request (no new money moved).",
    )
    risk_warnings: List[str] = Field(
        default_factory=list,
        description="Advisory risk warnings raised during evaluation (if any).",
    )
    security_checks: Dict[str, Any] = Field(
        default_factory=dict,
        description="Summary of security checks passed (PIN, risk, scan token, atomic lock).",
    )


# ────────────────────────────────────────────────────────────
# 4. POST /api/v1/consent/revoke
# ────────────────────────────────────────────────────────────

class RevokeRequest(BaseModel):
    """Body for consent revocation."""

    user_id: uuid.UUID = Field(description="UUID of the user revoking consent.")


class RevokeResponse(BaseModel):
    """Confirmation that consent and all biometric data have been erased."""

    user_id: uuid.UUID
    display_name: str
    revoked_consent_ids: list[uuid.UUID] = Field(
        description="All consent records that were stamped with revoked_at.",
    )
    biometric_template_deleted: bool = Field(
        description="Whether a biometric template was found and deleted.",
    )
    wallet_deactivated: bool = Field(
        description="Whether the demo wallet was moved to 'closed' status.",
    )
    message: str = Field(default="Consent revoked and biometric data erased.")


# ────────────────────────────────────────────────────────────
# 5. Wallet / Ledger UI Read Schemas
# ────────────────────────────────────────────────────────────

class WalletListItem(BaseModel):
    user_id: uuid.UUID
    display_name: str
    masked_id: str
    demo_balance: Decimal
    wallet_status: str
    consent_active: bool
    created_at: datetime


class WalletListResponse(BaseModel):
    wallets: List[WalletListItem]


class TransactionHistoryItem(BaseModel):
    txn_id: uuid.UUID
    direction: Literal["sent", "received"]
    counterparty_name: str
    counterparty_masked_id: str
    amount: Decimal
    status: str
    created_at: datetime


class AuditSummaryItem(BaseModel):
    event_id: uuid.UUID
    event_type: str
    outcome: str
    details: Dict[str, Any]
    created_at: datetime


class WalletSummaryResponse(BaseModel):
    user_id: uuid.UUID
    display_name: str
    masked_id: str
    demo_balance: Decimal
    wallet_status: str
    consent_active: bool
    transactions: List[TransactionHistoryItem]
    audit_events: List[AuditSummaryItem]
