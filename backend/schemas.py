"""
Face-to-Pay · Pydantic v2 Schemas
==================================
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    version: str


class ProblemDetail(BaseModel):
    """RFC 7807-style error envelope returned on 4xx / 5xx."""

    model_config = ConfigDict(populate_by_name=True)

    type: str = Field(default="about:blank")
    title: str
    status: int
    detail: str
    reason_code: Optional[str] = Field(default=None)


# ────────────────────────────────────────────────────────────
# 1. Auth: Register / Login / Logout / Profile
# ────────────────────────────────────────────────────────────

class FundingMethodItem(BaseModel):
    method_id: uuid.UUID
    method_type: Literal["upi", "card", "netbanking"]
    label: str
    masked_identifier: str
    details: Dict[str, Any] = Field(default_factory=dict)
    is_default: bool = False
    created_at: datetime


class AuthUserProfile(BaseModel):
    user_id: uuid.UUID
    full_name: str
    email: Optional[str] = None
    phone_number: Optional[str] = None
    masked_id: str
    handle: str
    demo_balance: Decimal
    wallet_status: str
    consent_active: bool
    consent_granted_at: Optional[datetime] = None
    created_at: datetime


class AuthSessionResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    user: AuthUserProfile
    funding_methods: List[FundingMethodItem] = Field(default_factory=list)


class LoginRequest(BaseModel):
    identifier: str = Field(min_length=3, max_length=255, description="Email or phone number")
    password: str = Field(min_length=1, max_length=128)


class LogoutResponse(BaseModel):
    logged_out: bool = True
    message: str = "Signed out successfully."


class VerifyPinRequest(BaseModel):
    auth_pin: str = Field(min_length=4, max_length=4, pattern=r"^\d{4}$")


class VerifyPinResponse(BaseModel):
    verified: bool
    user_id: uuid.UUID
    display_name: str
    masked_id: str
    demo_balance: Decimal


# ────────────────────────────────────────────────────────────
# 2. Funding Methods & Add Funds
# ────────────────────────────────────────────────────────────

_UPI_RE = re.compile(r"^[A-Za-z0-9.\-_]{2,64}@[A-Za-z0-9.\-_]{2,32}$")
_CARD_EXPIRY_RE = re.compile(r"^(0[1-9]|1[0-2])\/(\d{2}|\d{4})$")
_IFSC_RE = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")


class FundingMethodCreateRequest(BaseModel):
    method_type: Literal["upi", "card", "netbanking"]
    upi_id: Optional[str] = None
    card_number: Optional[str] = None
    card_holder: Optional[str] = None
    expiry: Optional[str] = None
    cvv: Optional[str] = None
    bank_name: Optional[str] = None
    account_number: Optional[str] = None
    ifsc_code: Optional[str] = None
    is_default: bool = False

    @model_validator(mode="after")
    def validate_method_fields(self) -> "FundingMethodCreateRequest":
        if self.method_type == "upi":
            upi = (self.upi_id or "").strip()
            if not _UPI_RE.match(upi):
                raise ValueError("Enter a valid UPI ID (e.g. name@okaxis).")
            self.upi_id = upi.lower()
        elif self.method_type == "card":
            digits = re.sub(r"\D", "", self.card_number or "")
            if not (13 <= len(digits) <= 19):
                raise ValueError("Card number must be 13 to 19 digits.")
            exp = (self.expiry or "").strip()
            if not _CARD_EXPIRY_RE.match(exp):
                raise ValueError("Card expiry must be in MM/YY format.")
            cvv = re.sub(r"\D", "", self.cvv or "")
            if not (3 <= len(cvv) <= 4):
                raise ValueError("CVV must be 3 or 4 digits.")
            self.card_number = digits
            self.expiry = exp
            self.cvv = cvv
        elif self.method_type == "netbanking":
            acct = re.sub(r"\s+", "", self.account_number or "")
            if not re.match(r"^\d{6,18}$", acct):
                raise ValueError("Account number must be 6 to 18 digits.")
            ifsc = (self.ifsc_code or "").strip().upper()
            if not _IFSC_RE.match(ifsc):
                raise ValueError("IFSC code must be 11 characters (e.g. HDFC0001234).")
            self.account_number = acct
            self.ifsc_code = ifsc
            self.bank_name = (self.bank_name or f"{ifsc[:4]} Bank").strip()
        return self


_IDEMPOTENCY_KEY_RE = re.compile(r"^[A-Za-z0-9\-_]{8,128}$")


class AddFundsRequest(BaseModel):
    amount: Decimal = Field(
        gt=Decimal("0"),
        le=Decimal("100000"),
        max_digits=12,
        decimal_places=2,
    )
    idempotency_key: str = Field(min_length=8, max_length=128)
    funding_method_id: Optional[uuid.UUID] = None
    method_type: Optional[Literal["upi", "card", "netbanking"]] = None
    upi_id: Optional[str] = None
    card_number: Optional[str] = None
    card_holder: Optional[str] = None
    expiry: Optional[str] = None
    cvv: Optional[str] = None
    bank_name: Optional[str] = None
    account_number: Optional[str] = None
    ifsc_code: Optional[str] = None
    save_method: bool = True

    @field_validator("idempotency_key")
    @classmethod
    def check_idem(cls, v: str) -> str:
        if not _IDEMPOTENCY_KEY_RE.match(v):
            raise ValueError("idempotency_key must be 8–128 alphanumeric / dash / underscore characters.")
        return v

    @model_validator(mode="after")
    def validate_source(self) -> "AddFundsRequest":
        if self.funding_method_id is None:
            if self.method_type is None:
                raise ValueError("Select a linked funding method or provide method_type.")
            FundingMethodCreateRequest(
                method_type=self.method_type,
                upi_id=self.upi_id,
                card_number=self.card_number,
                card_holder=self.card_holder,
                expiry=self.expiry,
                cvv=self.cvv,
                bank_name=self.bank_name,
                account_number=self.account_number,
                ifsc_code=self.ifsc_code,
            )
        return self


class AddFundsResponse(BaseModel):
    txn_id: uuid.UUID
    txn_ref: str
    user_id: uuid.UUID
    amount: Decimal
    balance_after: Decimal
    method_type: str
    method_label: str
    masked_source: str
    saved_method: Optional[FundingMethodItem] = None
    idempotent_replay: bool = False
    created_at: datetime
    message: str = "Funds added to wallet."


# ────────────────────────────────────────────────────────────
# 3. POST /api/v1/biometrics/identify
# ────────────────────────────────────────────────────────────

class IdentifyResponse(BaseModel):
    user_id: uuid.UUID
    display_name: str
    masked_id: str
    handle: str
    confidence: float = Field(ge=0.0, le=1.0)
    liveness_verified: bool = Field(default=True)
    scan_token: str


# ────────────────────────────────────────────────────────────
# 4. POST /api/v1/wallet/transfer
# ────────────────────────────────────────────────────────────

class TransferRequest(BaseModel):
    receiver_id: uuid.UUID = Field(description="UUID of the matched receiving user.")
    amount: Decimal = Field(
        gt=Decimal("0"),
        max_digits=12,
        decimal_places=2,
    )
    auth_pin: str = Field(
        min_length=4,
        max_length=4,
        pattern=r"^\d{4}$",
        description="Logged-in payer's 4-digit Payment PIN.",
    )
    idempotency_key: str = Field(min_length=8, max_length=128)
    scan_token: str = Field(
        min_length=10,
        description="Mandatory single-use HMAC-signed token issued by /biometrics/identify.",
    )

    @field_validator("idempotency_key")
    @classmethod
    def key_format(cls, v: str) -> str:
        if not _IDEMPOTENCY_KEY_RE.match(v):
            raise ValueError(
                "idempotency_key must be 8–128 alphanumeric / dash / underscore characters."
            )
        return v


class TransferResponse(BaseModel):
    txn_id: uuid.UUID
    txn_ref: str
    sender_id: uuid.UUID
    receiver_id: uuid.UUID
    amount: Decimal
    sender_balance_after: Decimal
    status: str
    idempotency_key: str
    message: str = "Transfer completed successfully."
    idempotent_replay: bool = False
    risk_warnings: List[str] = Field(default_factory=list)
    security_checks: Dict[str, Any] = Field(default_factory=dict)


# ────────────────────────────────────────────────────────────
# 5. POST /api/v1/consent/revoke
# ────────────────────────────────────────────────────────────

class RevokeResponse(BaseModel):
    user_id: uuid.UUID
    display_name: str
    revoked_consent_ids: List[uuid.UUID]
    biometric_template_deleted: bool
    wallet_deactivated: bool
    message: str = "Consent revoked and biometric data erased."


# ────────────────────────────────────────────────────────────
# 6. Authenticated Wallet Summary
# ────────────────────────────────────────────────────────────

class TransactionHistoryItem(BaseModel):
    txn_id: uuid.UUID
    txn_ref: str
    txn_type: str
    direction: Literal["sent", "received", "credit"]
    counterparty_name: str
    counterparty_masked_id: str
    description: Optional[str] = None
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
    user: AuthUserProfile
    funding_methods: List[FundingMethodItem]
    transactions: List[TransactionHistoryItem]
    audit_events: List[AuditSummaryItem]
