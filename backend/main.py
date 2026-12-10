"""
Face-to-Pay · FastAPI Application
==================================

Endpoints
---------
  POST   /api/v1/auth/register               – register user + biometric face enrollment + JWT
  POST   /api/v1/auth/login                  – email/phone + password login -> JWT
  POST   /api/v1/auth/logout                 – revoke current JWT session
  GET    /api/v1/auth/me                     – signed-in user profile, wallet & funding methods
  POST   /api/v1/auth/verify-pin             – verify logged-in payer's 4-digit PIN
  GET    /api/v1/wallets/me/summary          – signed-in user's balance, ledger & audit log
  POST   /api/v1/wallet/funding-methods      – link UPI, Card, or Net Banking method
  DELETE /api/v1/wallet/funding-methods/{id} – unlink a saved funding method
  POST   /api/v1/wallet/add-funds            – credit signed-in user's wallet via UPI/Card/NetBanking
  POST   /api/v1/biometrics/identify         – mandatory live face match across consented users (excl. self)
  POST   /api/v1/wallet/transfer             – scan-token + PIN + risk-gated atomic transfer
  POST   /api/v1/consent/revoke              – GDPR-compliant consent & biometric erasure
"""

from __future__ import annotations

import logging
import os
import re
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np
from fastapi import (
    BackgroundTasks,
    Depends,
    FastAPI,
    File,
    Form,
    HTTPException,
    Request,
    UploadFile,
    status,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from sqlalchemy import desc, func, or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import backend.database as db_module
from backend.database import get_db
from backend.email_service import (
    send_account_opened_email,
    send_security_alert_email,
    send_topup_email,
    send_transfer_credit_email,
    send_transfer_debit_email,
)
from backend.face_pipeline import get_pipeline
from backend.models import (
    AuditEvent,
    AuthSession,
    Base,
    BiometricTemplate,
    ConsentRecord,
    FundingMethod,
    Transaction,
    TxnStatus,
    User,
    UserStatus,
    Wallet,
    WalletStatus,
)
from backend.risk_engine import TransactionRiskEngine
from backend.schemas import (
    AddFundsRequest,
    AddFundsResponse,
    AuditSummaryItem,
    AuthSessionResponse,
    AuthUserProfile,
    FundingMethodCreateRequest,
    FundingMethodItem,
    IdentifyResponse,
    LoginRequest,
    LogoutResponse,
    ProblemDetail,
    RevokeResponse,
    TransactionHistoryItem,
    TransferRequest,
    TransferResponse,
    VerifyPinRequest,
    VerifyPinResponse,
    WalletSummaryResponse,
)
from backend.security import (
    JWT_TTL_SECONDS,
    create_access_token,
    create_scan_token,
    decode_access_token,
    decrypt_embedding,
    delete_pin,
    encrypt_embedding,
    ensure_pin_table,
    hash_password,
    hash_pin,
    is_pin_locked,
    mask_handle,
    mask_user_id,
    record_pin_failure,
    reset_pin_failures,
    set_demo_pin,
    verify_password,
    verify_pin,
    verify_scan_token,
)

_risk_engine = TransactionRiskEngine()

CONSENT_VERSION: str = os.getenv("CONSENT_VERSION", "v1.0")
MAX_IMAGE_BYTES: int = int(os.getenv("MAX_IMAGE_BYTES", str(10 * 1024 * 1024)))
INITIAL_WALLET_BALANCE = Decimal("0.00")
_PIN_RE = re.compile(r"^\d{4}$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_EMAIL_DOMAIN_TYPOS = {
    "gmai.com": "gmail.com",
    "gmial.com": "gmail.com",
    "gmal.com": "gmail.com",
    "gamil.com": "gmail.com",
    "gmail.con": "gmail.com",
    "yaho.com": "yahoo.com",
    "yahooo.com": "yahoo.com",
    "outlok.com": "outlook.com",
    "hotmai.com": "hotmail.com",
}
_PHONE_RE = re.compile(r"^\+?\d{10,15}$")

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_DIST_DIR = _PROJECT_ROOT / "dist"

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO)

_bearer_scheme = HTTPBearer(auto_error=False)


def _ensure_schema() -> None:
    """Create / upgrade tables cleanly on both SQLite dev and PostgreSQL."""
    db_url = os.getenv("DATABASE_URL", db_module.DATABASE_URL)
    if db_url in ("sqlite://", "sqlite:///:memory:"):
        return

    if not db_url.startswith("sqlite"):
        with db_module.SessionLocal() as s:
            ensure_pin_table(s)
            s.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS email VARCHAR(255)"))
            s.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS phone_number VARCHAR(32)"))
            s.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS password_hash BYTEA"))
            s.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS pin_hash BYTEA"))
            s.execute(
                text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email_unique "
                    "ON users (LOWER(email)) WHERE email IS NOT NULL"
                )
            )
            s.execute(
                text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_phone_unique "
                    "ON users (phone_number) WHERE phone_number IS NOT NULL"
                )
            )
            s.execute(
                text(
                    "ALTER TABLE transactions ADD COLUMN IF NOT EXISTS txn_type VARCHAR(32) NOT NULL DEFAULT 'p2p_transfer'"
                )
            )
            s.execute(
                text(
                    "ALTER TABLE transactions ADD COLUMN IF NOT EXISTS description VARCHAR(255)"
                )
            )
            s.execute(text("CREATE SEQUENCE IF NOT EXISTS txn_display_seq START WITH 10000001"))
            s.execute(text("ALTER TABLE transactions ADD COLUMN IF NOT EXISTS txn_number BIGINT"))
            s.execute(
                text(
                    """
                    WITH ordered AS (
                        SELECT txn_id, nextval('txn_display_seq') AS seq_val
                        FROM (
                            SELECT txn_id FROM transactions
                            WHERE txn_number IS NULL
                            ORDER BY created_at ASC, txn_id ASC
                        ) sub
                    )
                    UPDATE transactions t
                    SET txn_number = ordered.seq_val
                    FROM ordered
                    WHERE t.txn_id = ordered.txn_id
                    """
                )
            )
            s.execute(
                text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS idx_txn_number_unique "
                    "ON transactions (txn_number) WHERE txn_number IS NOT NULL"
                )
            )
            s.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS auth_sessions (
                        jti VARCHAR(64) PRIMARY KEY,
                        user_id UUID NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
                        revoked_at TIMESTAMPTZ,
                        expires_at TIMESTAMPTZ NOT NULL,
                        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
                    )
                    """
                )
            )
            s.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS funding_methods (
                        method_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                        user_id UUID NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
                        method_type VARCHAR(32) NOT NULL,
                        label VARCHAR(120) NOT NULL,
                        masked_identifier VARCHAR(128) NOT NULL,
                        details_json JSONB NOT NULL DEFAULT '{}'::jsonb,
                        is_default BOOLEAN NOT NULL DEFAULT false,
                        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
                    )
                    """
                )
            )
            s.commit()
        return

    pg_defaults = {"gen_random_uuid()", "'{}'::jsonb"}
    patched = []
    for table in Base.metadata.tables.values():
        for col in table.columns:
            sd = col.server_default
            if sd is not None:
                sd_str = str(sd.arg) if hasattr(sd, "arg") else ""
                if any(expr in sd_str for expr in pg_defaults):
                    patched.append((col, sd))
                    col.server_default = None
    try:
        Base.metadata.create_all(bind=db_module.engine, checkfirst=True)
    finally:
        for col, original_sd in patched:
            col.server_default = original_sd

    with db_module.SessionLocal() as s:
        ensure_pin_table(s)
        s.commit()


@asynccontextmanager
async def lifespan(app: FastAPI):
    _ensure_schema()
    logger.info("Warming up BiometricPipeline …")
    get_pipeline()
    logger.info("BiometricPipeline ready.  model_ready=%s", get_pipeline().is_model_ready)
    yield
    logger.info("Face-to-Pay API shutting down.")


app = FastAPI(
    title="Face-to-Pay API",
    version="2.0.0",
    description=(
        "Privacy-first facial biometric payment platform with individual JWT authentication, "
        "universal biometric discovery, multi-method wallet funding, and risk-gated transfers."
    ),
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
)

_extra_origins = [
    o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:3001",
        "http://127.0.0.1:3001",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
        *_extra_origins,
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("Permissions-Policy", "camera=(self)")
    return response


@app.exception_handler(HTTPException)
async def problem_detail_handler(request: Request, exc: HTTPException) -> JSONResponse:
    detail = exc.detail
    if isinstance(detail, dict):
        body = detail
    else:
        body = ProblemDetail(
            title=_status_title(exc.status_code),
            status=exc.status_code,
            detail=str(detail),
        ).model_dump(exclude_none=True)
    return JSONResponse(status_code=exc.status_code, content=body)


def _status_title(code: int) -> str:
    titles = {
        400: "Bad Request",
        401: "Unauthorized",
        403: "Forbidden",
        404: "Not Found",
        409: "Conflict",
        422: "Unprocessable Entity",
        429: "Too Many Requests",
        500: "Internal Server Error",
    }
    return titles.get(code, "Error")


def _problem(status_code: int, detail: str, reason_code: str | None = None) -> HTTPException:
    body = ProblemDetail(
        title=_status_title(status_code),
        status=status_code,
        detail=detail,
        reason_code=reason_code,
    ).model_dump(exclude_none=True)
    return HTTPException(status_code=status_code, detail=body)


# ────────────────────────────────────────────────────────────
# Internal helpers
# ────────────────────────────────────────────────────────────

def _decode_image(raw: bytes) -> np.ndarray:
    arr = np.frombuffer(raw, dtype=np.uint8)
    frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if frame is None:
        raise _problem(
            status.HTTP_400_BAD_REQUEST,
            "The uploaded file could not be decoded as an image. "
            "Accepted formats: JPEG, PNG, BMP, WEBP.",
            reason_code="INVALID_IMAGE",
        )
    return frame


def _extract_embedding_robust(
    pipeline: Any,
    aligned_face: np.ndarray,
    full_frame: np.ndarray,
    liveness_meta: Optional[Dict[str, Any]] = None,
) -> np.ndarray:
    if liveness_meta is not None:
        cached_emb = liveness_meta.get("embedding")
        if isinstance(cached_emb, np.ndarray) and cached_emb.ndim == 1 and cached_emb.size > 0:
            norm = float(np.linalg.norm(cached_emb))
            if norm > 1e-10:
                return cached_emb.astype(np.float32) / norm
    try:
        return pipeline.extract_embedding(aligned_face)
    except ValueError:
        if aligned_face is not full_frame:
            return pipeline.extract_embedding(full_frame)
        raise


def _write_audit(
    db: Session,
    *,
    actor_id: uuid.UUID | None,
    event_type: str,
    outcome: str,
    details: Dict[str, Any],
) -> None:
    db.add(
        AuditEvent(
            actor_id=actor_id,
            event_type=event_type,
            outcome=outcome,
            details=details,
        )
    )


def _active_consent_record(db: Session, user_id: uuid.UUID) -> Optional[ConsentRecord]:
    return db.execute(
        select(ConsentRecord)
        .where(
            (ConsentRecord.user_id == user_id)
            & (ConsentRecord.revoked_at.is_(None))
        )
        .order_by(desc(ConsentRecord.granted_at))
        .limit(1)
    ).scalar_one_or_none()


def _has_active_consent(db: Session, user_id: uuid.UUID) -> bool:
    return _active_consent_record(db, user_id) is not None


def _next_txn_number(db: Session) -> int:
    """Allocate the next sequential human-readable numeric transaction number."""
    bind = db.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        return int(db.execute(text("SELECT nextval('txn_display_seq')")).scalar_one())
    return int(
        db.execute(
            text("SELECT COALESCE(MAX(txn_number), 10000000) + 1 FROM transactions")
        ).scalar_one()
    )


def format_txn_ref(txn_number: Optional[int], fallback_uuid: Optional[uuid.UUID] = None) -> str:
    """Format a sequential normal number as ``TXN-1000-0001`` (never shows internal UUID)."""
    num = txn_number
    if num is None:
        num = 10000000 + (fallback_uuid.int % 89999999) if fallback_uuid else 10000001
    digits = str(int(num))
    if len(digits) == 8:
        return f"TXN-{digits[:4]}-{digits[4:]}"
    return f"TXN-{digits}"


def _load_active_biometric_candidates(db: Session) -> List[Dict[str, Any]]:
    """Load and decrypt all active consented user embeddings for matching/dedup."""
    stmt = (
        select(BiometricTemplate, User)
        .join(User, User.user_id == BiometricTemplate.user_id)
        .join(
            ConsentRecord,
            (ConsentRecord.user_id == User.user_id)
            & (ConsentRecord.revoked_at.is_(None)),
        )
        .where(User.status == UserStatus.ACTIVE)
    )
    rows = db.execute(stmt).all()
    candidates: List[Dict[str, Any]] = []
    for tpl, user in rows:
        try:
            decrypted_bytes = decrypt_embedding(tpl.embedding)
            emb_arr = np.frombuffer(decrypted_bytes, dtype=np.float32).copy()
            candidates.append(
                {
                    "user_id": user.user_id,
                    "display_name": user.display_name,
                    "embedding": emb_arr,
                    "template_id": tpl.template_id,
                }
            )
        except Exception:
            logger.warning("Skipping unreadable/corrupt template for user %s", user.user_id)
    return candidates


def _normalize_phone(raw: str) -> str:
    cleaned = re.sub(r"[\s\-()]", "", (raw or "").strip())
    if not _PHONE_RE.match(cleaned):
        raise _problem(
            status.HTTP_400_BAD_REQUEST,
            "Enter a valid 10–15 digit phone number.",
            reason_code="INVALID_PHONE",
        )
    return cleaned


def _build_funding_item(fm: FundingMethod) -> FundingMethodItem:
    return FundingMethodItem(
        method_id=fm.method_id,
        method_type=fm.method_type,  # type: ignore[arg-type]
        label=fm.label,
        masked_identifier=fm.masked_identifier,
        details=fm.details_json or {},
        is_default=bool(fm.is_default),
        created_at=fm.created_at,
    )


def _list_user_funding_methods(db: Session, user_id: uuid.UUID) -> List[FundingMethodItem]:
    rows = db.execute(
        select(FundingMethod)
        .where(FundingMethod.user_id == user_id)
        .order_by(desc(FundingMethod.is_default), desc(FundingMethod.created_at))
    ).scalars().all()
    return [_build_funding_item(r) for r in rows]


def _build_user_profile(db: Session, user: User, wallet: Wallet) -> AuthUserProfile:
    consent = _active_consent_record(db, user.user_id)
    return AuthUserProfile(
        user_id=user.user_id,
        full_name=user.display_name,
        email=user.email,
        phone_number=user.phone_number,
        masked_id=mask_user_id(user.user_id),
        handle=mask_handle(user.display_name, user.user_id),
        demo_balance=wallet.demo_balance,
        wallet_status=wallet.status.value,
        consent_active=consent is not None,
        consent_granted_at=consent.granted_at if consent else None,
        created_at=user.created_at,
    )


def _create_auth_session_response(
    db: Session,
    user: User,
    wallet: Wallet,
) -> AuthSessionResponse:
    token, jti, exp_epoch = create_access_token(user.user_id, user.email)
    session_row = AuthSession(
        jti=jti,
        user_id=user.user_id,
        expires_at=datetime.fromtimestamp(exp_epoch, tz=timezone.utc),
    )
    db.add(session_row)
    db.commit()

    return AuthSessionResponse(
        access_token=token,
        token_type="bearer",
        expires_in=JWT_TTL_SECONDS,
        user=_build_user_profile(db, user, wallet),
        funding_methods=_list_user_funding_methods(db, user.user_id),
    )


def _get_auth_context(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer_scheme),
    db: Session = Depends(get_db),
) -> Tuple[User, Dict[str, Any]]:
    if not credentials or not credentials.credentials:
        raise _problem(
            status.HTTP_401_UNAUTHORIZED,
            "Authentication required. Please sign in to continue.",
            reason_code="AUTH_REQUIRED",
        )
    try:
        payload = decode_access_token(credentials.credentials)
        user_uuid = uuid.UUID(str(payload["sub"]))
        jti = str(payload["jti"])
    except Exception as exc:
        raise _problem(
            status.HTTP_401_UNAUTHORIZED,
            str(exc) or "Invalid or expired session token.",
            reason_code="INVALID_TOKEN",
        ) from exc

    session_row: Optional[AuthSession] = db.get(AuthSession, jti)
    if session_row is None or session_row.revoked_at is not None:
        raise _problem(
            status.HTTP_401_UNAUTHORIZED,
            "Your session has been signed out or revoked. Please sign in again.",
            reason_code="SESSION_REVOKED",
        )
    exp = session_row.expires_at
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    if exp < datetime.now(tz=timezone.utc):
        raise _problem(
            status.HTTP_401_UNAUTHORIZED,
            "Session expired. Please sign in again.",
            reason_code="SESSION_EXPIRED",
        )

    user: Optional[User] = db.get(User, user_uuid)
    if user is None or user.status != UserStatus.ACTIVE:
        raise _problem(
            status.HTTP_401_UNAUTHORIZED,
            "User account is inactive or no longer exists.",
            reason_code="USER_INACTIVE",
        )

    return user, payload


def get_current_user(
    ctx: Tuple[User, Dict[str, Any]] = Depends(_get_auth_context),
) -> User:
    return ctx[0]


def _card_brand(digits: str) -> str:
    if digits.startswith("4"):
        return "Visa"
    if digits[:2] in {"51", "52", "53", "54", "55"}:
        return "Mastercard"
    if digits.startswith(("60", "65", "81", "82")):
        return "RuPay"
    if digits.startswith(("34", "37")):
        return "Amex"
    return "Card"


def _persist_funding_method(
    db: Session,
    user_id: uuid.UUID,
    req: FundingMethodCreateRequest,
) -> FundingMethod:
    if req.method_type == "upi":
        label = req.upi_id or ""
        masked = label
        details: Dict[str, Any] = {"upi_id": label}
    elif req.method_type == "card":
        digits = req.card_number or ""
        last4 = digits[-4:]
        brand = _card_brand(digits)
        label = f"{brand} •••• {last4}"
        masked = f"•••• •••• •••• {last4}"
        details = {
            "brand": brand,
            "last4": last4,
            "expiry": req.expiry,
            "card_holder": (req.card_holder or "").strip() or None,
        }
    else:
        acct = req.account_number or ""
        last4 = acct[-4:]
        bank = req.bank_name or "Bank"
        label = f"{bank} •••• {last4}"
        masked = f"A/C •••• {last4}"
        details = {
            "bank_name": bank,
            "last4": last4,
            "ifsc_code": req.ifsc_code,
        }

    # Avoid duplicating identical funding method for the same user
    existing = db.execute(
        select(FundingMethod).where(
            FundingMethod.user_id == user_id,
            FundingMethod.method_type == req.method_type,
            FundingMethod.masked_identifier == masked,
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing

    if req.is_default:
        for row in db.execute(
            select(FundingMethod).where(FundingMethod.user_id == user_id)
        ).scalars().all():
            row.is_default = False

    fm = FundingMethod(
        user_id=user_id,
        method_type=req.method_type,
        label=label,
        masked_identifier=masked,
        details_json=details,
        is_default=req.is_default,
    )
    db.add(fm)
    db.flush()
    return fm


# ────────────────────────────────────────────────────────────
# Health check
# ────────────────────────────────────────────────────────────

@app.get("/health", tags=["ops"])
def health_check() -> Dict[str, Any]:
    return {
        "status": "ok",
        "version": app.version,
        "biometric_model_ready": get_pipeline().is_model_ready,
    }


# ════════════════════════════════════════════════════════════
# 1. Authentication & Biometric Registration
# ════════════════════════════════════════════════════════════

@app.post(
    "/api/v1/auth/register",
    response_model=AuthSessionResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["auth"],
    summary="Register a new individual user with mandatory live face enrollment",
)
async def register(
    background_tasks: BackgroundTasks,
    full_name: str = Form(..., min_length=2, max_length=120),
    email: str = Form(..., min_length=5, max_length=255),
    phone_number: str = Form(..., min_length=10, max_length=32),
    password: str = Form(..., min_length=8, max_length=128),
    pin: str = Form(..., min_length=4, max_length=4),
    consent_given: bool = Form(...),
    image: UploadFile = File(..., description="Mandatory live face capture (JPEG/PNG/BMP/WEBP)."),
    db: Session = Depends(get_db),
) -> AuthSessionResponse:
    """Create an individual account with password, 4-digit PIN, consent, and encrypted 512-D face template."""
    if not consent_given:
        raise _problem(
            status.HTTP_400_BAD_REQUEST,
            "Explicit biometric consent is required to register.",
            reason_code="CONSENT_REQUIRED",
        )

    clean_name = full_name.strip()
    if len(clean_name) < 2:
        raise _problem(status.HTTP_400_BAD_REQUEST, "Full name must be at least 2 characters.", reason_code="INVALID_NAME")

    clean_email = email.strip().lower()
    if not _EMAIL_RE.match(clean_email):
        raise _problem(status.HTTP_400_BAD_REQUEST, "Enter a valid email address.", reason_code="INVALID_EMAIL")
    email_domain = clean_email.split("@", 1)[1]
    if email_domain in _EMAIL_DOMAIN_TYPOS:
        suggested = _EMAIL_DOMAIN_TYPOS[email_domain]
        raise _problem(
            status.HTTP_400_BAD_REQUEST,
            f"Email domain '@{email_domain}' looks like a typo. Did you mean '@{suggested}'?",
            reason_code="INVALID_EMAIL",
        )

    clean_phone = _normalize_phone(phone_number)

    if len(password) < 8:
        raise _problem(status.HTTP_400_BAD_REQUEST, "Password must be at least 8 characters.", reason_code="WEAK_PASSWORD")

    clean_pin = pin.strip()
    if not _PIN_RE.match(clean_pin):
        raise _problem(
            status.HTTP_400_BAD_REQUEST,
            "Payment PIN must be exactly 4 numeric digits.",
            reason_code="INVALID_PIN_FORMAT",
        )

    existing_user = db.execute(
        select(User).where(
            or_(
                func.lower(User.email) == clean_email,
                User.phone_number == clean_phone,
            )
        )
    ).scalar_one_or_none()
    if existing_user is not None:
        raise _problem(
            status.HTTP_409_CONFLICT,
            "An account with this email or phone number already exists. Please sign in instead.",
            reason_code="ACCOUNT_EXISTS",
        )

    raw = await image.read()
    if len(raw) > MAX_IMAGE_BYTES:
        raise _problem(
            status.HTTP_400_BAD_REQUEST,
            f"Image exceeds maximum allowed size of {MAX_IMAGE_BYTES // (1024*1024)} MB.",
            reason_code="IMAGE_TOO_LARGE",
        )

    frame = _decode_image(raw)
    pipeline = get_pipeline()

    quality_ok, quality_msg = pipeline.check_image_quality(frame)
    if not quality_ok:
        raise _problem(
            status.HTTP_400_BAD_REQUEST,
            f"Image quality check failed: {quality_msg}",
            reason_code="IMAGE_QUALITY_FAIL",
        )

    is_live, liveness_meta = pipeline.detect_and_check_liveness(frame)
    if not is_live:
        raise _problem(
            status.HTTP_400_BAD_REQUEST,
            f"Liveness check failed: {liveness_meta.get('reason', 'Unknown reason')}",
            reason_code="LIVENESS_FAIL",
        )

    aligned_face = liveness_meta.get("aligned_face")
    if aligned_face is None:
        aligned_face = frame

    try:
        embedding: np.ndarray = _extract_embedding_robust(pipeline, aligned_face, frame, liveness_meta)
    except (RuntimeError, ValueError) as exc:
        raise _problem(
            status.HTTP_400_BAD_REQUEST,
            f"Embedding extraction failed: {exc}",
            reason_code="EMBEDDING_FAIL",
        ) from exc

    # ── Duplicate face guard (no double registration of the same person) ──
    existing_candidates = _load_active_biometric_candidates(db)
    if existing_candidates:
        dup_fn = getattr(pipeline, "find_duplicate_match", None) or pipeline.find_best_match
        dup_match = dup_fn(embedding, existing_candidates)
        if dup_match is not None:
            dup_uid = dup_match["user_id"]
            dup_handle = mask_handle(dup_match.get("display_name", ""), dup_uid)
            _write_audit(
                db,
                actor_id=dup_uid,
                event_type="user.register",
                outcome="duplicate_face_rejected",
                details={
                    "attempted_email": clean_email,
                    "similarity": round(float(dup_match.get("similarity", 0.0)), 4),
                },
            )
            db.commit()
            raise _problem(
                status.HTTP_409_CONFLICT,
                f"This face is already registered to an existing account ({dup_handle}). "
                "Duplicate face registration is not allowed — please sign in instead.",
                reason_code="FACE_ALREADY_REGISTERED",
            )

    encrypted_embedding_bytes = encrypt_embedding(embedding.astype(np.float32).tobytes())
    model_version = pipeline.cfg.detection_model
    pw_hash = hash_password(password)
    p_hash = hash_pin(clean_pin)

    try:
        user = User(
            display_name=clean_name,
            email=clean_email,
            phone_number=clean_phone,
            password_hash=pw_hash,
            pin_hash=p_hash,
            status=UserStatus.ACTIVE,
        )
        db.add(user)
        db.flush()

        consent = ConsentRecord(
            user_id=user.user_id,
            consent_version=CONSENT_VERSION,
        )
        db.add(consent)

        template = BiometricTemplate(
            user_id=user.user_id,
            embedding=encrypted_embedding_bytes,
            model_version=model_version,
        )
        db.add(template)

        wallet = Wallet(
            user_id=user.user_id,
            demo_balance=INITIAL_WALLET_BALANCE,
            status=WalletStatus.ACTIVE,
        )
        db.add(wallet)

        _write_audit(
            db,
            actor_id=user.user_id,
            event_type="user.register",
            outcome="success",
            details={
                "email": clean_email,
                "consent_version": CONSENT_VERSION,
                "model_version": model_version,
                "embedding_encrypted": True,
                "liveness_meta": {
                    k: v for k, v in liveness_meta.items()
                    if k not in ("aligned_face", "embedding")
                },
            },
        )
        db.commit()
        db.refresh(user)
        db.refresh(wallet)

        set_demo_pin(user.user_id, clean_pin, db=db, hashed_pin=p_hash)
    except IntegrityError as exc:
        db.rollback()
        logger.exception("DB integrity error during registration: %s", exc)
        raise _problem(
            status.HTTP_409_CONFLICT,
            "An account with this email or phone number already exists.",
            reason_code="ACCOUNT_EXISTS",
        ) from exc
    except Exception as exc:
        db.rollback()
        logger.exception("Unexpected error during registration: %s", exc)
        raise _problem(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "An unexpected error occurred during registration.",
        ) from exc

    background_tasks.add_task(
        send_account_opened_email,
        to_email=user.email,
        full_name=user.display_name,
        handle=mask_handle(user.display_name, user.user_id),
        masked_id=mask_user_id(user.user_id),
        opening_balance=wallet.demo_balance,
        created_at=user.created_at,
    )

    return _create_auth_session_response(db, user, wallet)


@app.post(
    "/api/v1/auth/login",
    response_model=AuthSessionResponse,
    tags=["auth"],
    summary="Sign in with email or phone number and password",
)
def login(
    body: LoginRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
) -> AuthSessionResponse:
    ident = body.identifier.strip()
    ident_lower = ident.lower()
    phone_norm = re.sub(r"[\s\-()]", "", ident)

    user: Optional[User] = db.execute(
        select(User).where(
            or_(
                func.lower(User.email) == ident_lower,
                User.phone_number == phone_norm,
            )
        )
    ).scalar_one_or_none()

    if user is None or user.status != UserStatus.ACTIVE or not verify_password(body.password, user.password_hash):
        if user is not None:
            _write_audit(
                db,
                actor_id=user.user_id,
                event_type="auth.login",
                outcome="rejected",
                details={"reason": "invalid_credentials"},
            )
            db.commit()
        raise _problem(
            status.HTTP_401_UNAUTHORIZED,
            "Invalid email/phone or password.",
            reason_code="INVALID_CREDENTIALS",
        )

    wallet: Optional[Wallet] = db.execute(
        select(Wallet).where(Wallet.user_id == user.user_id)
    ).scalar_one_or_none()
    if wallet is None:
        wallet = Wallet(user_id=user.user_id, demo_balance=INITIAL_WALLET_BALANCE, status=WalletStatus.ACTIVE)
        db.add(wallet)
        db.flush()

    _write_audit(
        db,
        actor_id=user.user_id,
        event_type="auth.login",
        outcome="success",
        details={"method": "password"},
    )
    background_tasks.add_task(
        send_security_alert_email,
        to_email=user.email,
        full_name=user.display_name,
        alert_title="New Sign-In to Your Account",
        alert_subtitle="Your Face-to-Pay account was just signed into using your password.",
        badge_text="Sign-In Notification",
        highlight_label="Current Wallet Balance",
        highlight_value=f"₹{wallet.demo_balance:,.2f}",
        details=[
            ("Account Holder", user.display_name),
            ("Handle", mask_handle(user.display_name, user.user_id)),
            ("Auth Method", "Email / Phone + Password"),
            ("Time", datetime.now(tz=timezone.utc).strftime("%d %b %Y, %H:%M UTC")),
        ],
        is_critical=False,
    )
    return _create_auth_session_response(db, user, wallet)


@app.post(
    "/api/v1/auth/logout",
    response_model=LogoutResponse,
    tags=["auth"],
    summary="Sign out and revoke the active session token",
)
def logout(
    ctx: Tuple[User, Dict[str, Any]] = Depends(_get_auth_context),
    db: Session = Depends(get_db),
) -> LogoutResponse:
    user, payload = ctx
    jti = str(payload["jti"])
    session_row: Optional[AuthSession] = db.get(AuthSession, jti)
    if session_row is not None and session_row.revoked_at is None:
        session_row.revoked_at = datetime.now(tz=timezone.utc)
    _write_audit(
        db,
        actor_id=user.user_id,
        event_type="auth.logout",
        outcome="success",
        details={"jti": jti[:8]},
    )
    db.commit()
    return LogoutResponse()


@app.get(
    "/api/v1/auth/me",
    response_model=AuthUserProfile,
    tags=["auth"],
    summary="Get signed-in user profile and wallet status",
)
def get_me(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AuthUserProfile:
    wallet = db.execute(
        select(Wallet).where(Wallet.user_id == current_user.user_id)
    ).scalar_one_or_none()
    if wallet is None:
        raise _problem(status.HTTP_404_NOT_FOUND, "Wallet not found.", reason_code="WALLET_NOT_FOUND")
    return _build_user_profile(db, current_user, wallet)


@app.post(
    "/api/v1/auth/verify-pin",
    response_model=VerifyPinResponse,
    tags=["auth"],
    summary="Verify logged-in payer's 4-digit PIN",
)
def verify_payer_pin(
    body: VerifyPinRequest,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> VerifyPinResponse:
    locked, retry_after = is_pin_locked(current_user.user_id, db=db)
    if locked:
        raise _problem(
            status.HTTP_429_TOO_MANY_REQUESTS,
            f"Too many incorrect PIN attempts. Try again in {retry_after} seconds.",
            reason_code="PIN_LOCKED",
        )

    wallet: Optional[Wallet] = db.execute(
        select(Wallet).where(Wallet.user_id == current_user.user_id)
    ).scalar_one_or_none()
    if wallet is None:
        raise _problem(status.HTTP_404_NOT_FOUND, "Active wallet not found.", reason_code="USER_NOT_FOUND")

    if not verify_pin(
        current_user.user_id,
        body.auth_pin,
        db=db,
        user_pin_hash=current_user.pin_hash,
    ):
        now_locked, remaining, retry_secs = record_pin_failure(current_user.user_id, db=db)
        _write_audit(
            db,
            actor_id=current_user.user_id,
            event_type="auth.verify_pin",
            outcome="locked" if now_locked else "rejected",
            details={"remaining_attempts": remaining},
        )
        db.commit()
        if now_locked:
            background_tasks.add_task(
                send_security_alert_email,
                to_email=current_user.email,
                full_name=current_user.display_name,
                alert_title="Payment PIN Temporarily Locked",
                alert_subtitle="5 consecutive invalid PIN attempts triggered a temporary security lockout.",
                badge_text="Security Lockout",
                highlight_label="Lockout Duration",
                highlight_value=f"{retry_secs} seconds",
                details=[
                    ("Account Holder", current_user.display_name),
                    ("Current Balance", f"₹{wallet.demo_balance:,.2f}"),
                    ("Event", "PIN Brute-Force Guard Triggered"),
                ],
                is_critical=True,
            )
            raise _problem(
                status.HTTP_429_TOO_MANY_REQUESTS,
                f"PIN locked after too many failed attempts. Retry in {retry_secs} seconds.",
                reason_code="PIN_LOCKED",
            )
        raise _problem(
            status.HTTP_400_BAD_REQUEST,
            f"Incorrect PIN. {remaining} attempt(s) remaining before temporary lock.",
            reason_code="INVALID_PIN",
        )

    reset_pin_failures(current_user.user_id, db=db)
    return VerifyPinResponse(
        verified=True,
        user_id=current_user.user_id,
        display_name=current_user.display_name,
        masked_id=mask_user_id(current_user.user_id),
        demo_balance=wallet.demo_balance,
    )


# ════════════════════════════════════════════════════════════
# 2. Individual Wallet, Funding Methods & Add Funds
# ════════════════════════════════════════════════════════════

@app.get(
    "/api/v1/wallets/me/summary",
    response_model=WalletSummaryResponse,
    tags=["wallet"],
    summary="Get signed-in user's wallet, funding methods, transactions, and audit log",
)
def get_my_wallet_summary(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> WalletSummaryResponse:
    wallet = db.execute(
        select(Wallet).where(Wallet.user_id == current_user.user_id)
    ).scalar_one_or_none()
    if wallet is None:
        raise _problem(status.HTTP_404_NOT_FOUND, "Wallet not found.", reason_code="WALLET_NOT_FOUND")

    txns = db.execute(
        select(Transaction)
        .where(
            or_(
                Transaction.sender_id == current_user.user_id,
                Transaction.receiver_id == current_user.user_id,
            )
        )
        .order_by(desc(Transaction.created_at))
        .limit(30)
    ).scalars().all()

    user_ids_to_lookup = {
        uid
        for t in txns
        for uid in (t.sender_id, t.receiver_id)
        if uid is not None and uid != current_user.user_id
    }
    name_map: Dict[uuid.UUID, str] = {}
    if user_ids_to_lookup:
        for u in db.execute(select(User).where(User.user_id.in_(user_ids_to_lookup))).scalars().all():
            name_map[u.user_id] = u.display_name

    history_items: List[TransactionHistoryItem] = []
    for t in txns:
        t_ref = format_txn_ref(t.txn_number, t.txn_id)
        if t.txn_type == "wallet_topup" or t.sender_id is None:
            history_items.append(
                TransactionHistoryItem(
                    txn_id=t.txn_id,
                    txn_ref=t_ref,
                    txn_type="wallet_topup",
                    direction="credit",
                    counterparty_name=t.description or "Wallet Top-Up",
                    counterparty_masked_id="Funding Source",
                    description=t.description,
                    amount=t.amount,
                    status=t.status.value,
                    created_at=t.created_at,
                )
            )
        else:
            is_sent = t.sender_id == current_user.user_id
            other_id = t.receiver_id if is_sent else t.sender_id
            other_name = name_map.get(other_id, "Erased User") if other_id else "Erased User"
            other_masked = mask_handle(other_name, other_id) if other_id else "erased…"
            history_items.append(
                TransactionHistoryItem(
                    txn_id=t.txn_id,
                    txn_ref=t_ref,
                    txn_type=t.txn_type or "p2p_transfer",
                    direction="sent" if is_sent else "received",
                    counterparty_name=other_name,
                    counterparty_masked_id=other_masked,
                    description=t.description,
                    amount=t.amount,
                    status=t.status.value,
                    created_at=t.created_at,
                )
            )

    audits = db.execute(
        select(AuditEvent)
        .where(AuditEvent.actor_id == current_user.user_id)
        .order_by(desc(AuditEvent.created_at))
        .limit(20)
    ).scalars().all()

    audit_items = [
        AuditSummaryItem(
            event_id=a.event_id,
            event_type=a.event_type,
            outcome=a.outcome,
            details=a.details or {},
            created_at=a.created_at,
        )
        for a in audits
    ]

    return WalletSummaryResponse(
        user=_build_user_profile(db, current_user, wallet),
        funding_methods=_list_user_funding_methods(db, current_user.user_id),
        transactions=history_items,
        audit_events=audit_items,
    )


@app.post(
    "/api/v1/wallet/funding-methods",
    response_model=FundingMethodItem,
    status_code=status.HTTP_201_CREATED,
    tags=["wallet"],
    summary="Link a UPI ID, Debit/Credit Card, or Net Banking account",
)
def add_funding_method(
    body: FundingMethodCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FundingMethodItem:
    fm = _persist_funding_method(db, current_user.user_id, body)
    _write_audit(
        db,
        actor_id=current_user.user_id,
        event_type="wallet.link_funding_method",
        outcome="success",
        details={
            "method_id": str(fm.method_id),
            "method_type": fm.method_type,
            "label": fm.label,
        },
    )
    db.commit()
    db.refresh(fm)
    return _build_funding_item(fm)


@app.delete(
    "/api/v1/wallet/funding-methods/{method_id}",
    tags=["wallet"],
    summary="Remove a linked funding method",
)
def remove_funding_method(
    method_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    fm = db.execute(
        select(FundingMethod).where(
            FundingMethod.method_id == method_id,
            FundingMethod.user_id == current_user.user_id,
        )
    ).scalar_one_or_none()
    if fm is None:
        raise _problem(status.HTTP_404_NOT_FOUND, "Funding method not found.", reason_code="NOT_FOUND")
    label = fm.label
    db.delete(fm)
    _write_audit(
        db,
        actor_id=current_user.user_id,
        event_type="wallet.unlink_funding_method",
        outcome="success",
        details={"method_id": str(method_id), "label": label},
    )
    db.commit()
    return {"deleted": True, "method_id": str(method_id)}


@app.post(
    "/api/v1/wallet/add-funds",
    response_model=AddFundsResponse,
    tags=["wallet"],
    summary="Add money to the signed-in user's wallet via UPI, Card, or Net Banking",
)
def add_funds(
    body: AddFundsRequest,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AddFundsResponse:
    if not _has_active_consent(db, current_user.user_id):
        raise _problem(
            status.HTTP_400_BAD_REQUEST,
            "Account consent has been revoked. Wallet cannot accept funds.",
            reason_code="WALLET_INACTIVE",
        )

    wallet: Optional[Wallet] = db.execute(
        select(Wallet)
        .where(Wallet.user_id == current_user.user_id)
        .with_for_update()
    ).scalar_one_or_none()
    if wallet is None or wallet.status != WalletStatus.ACTIVE:
        raise _problem(
            status.HTTP_400_BAD_REQUEST,
            "Active wallet not found for your account.",
            reason_code="WALLET_INACTIVE",
        )

    # Idempotency check
    existing_txn = db.execute(
        select(Transaction).where(Transaction.idempotency_key == body.idempotency_key)
    ).scalar_one_or_none()
    if existing_txn is not None and existing_txn.receiver_id == current_user.user_id:
        return AddFundsResponse(
            txn_id=existing_txn.txn_id,
            txn_ref=format_txn_ref(existing_txn.txn_number, existing_txn.txn_id),
            user_id=current_user.user_id,
            amount=existing_txn.amount,
            balance_after=wallet.demo_balance,
            method_type="saved",
            method_label=existing_txn.description or "Wallet Top-Up",
            masked_source="Saved Source",
            idempotent_replay=True,
            created_at=existing_txn.created_at,
            message="Idempotent replay: funds already credited.",
        )

    saved_item: Optional[FundingMethodItem] = None
    if body.funding_method_id is not None:
        fm = db.execute(
            select(FundingMethod).where(
                FundingMethod.method_id == body.funding_method_id,
                FundingMethod.user_id == current_user.user_id,
            )
        ).scalar_one_or_none()
        if fm is None:
            raise _problem(
                status.HTTP_404_NOT_FOUND,
                "Selected funding method was not found.",
                reason_code="FUNDING_METHOD_NOT_FOUND",
            )
        method_type = fm.method_type
        method_label = fm.label
        masked_source = fm.masked_identifier
    else:
        create_req = FundingMethodCreateRequest(
            method_type=body.method_type,  # type: ignore[arg-type]
            upi_id=body.upi_id,
            card_number=body.card_number,
            card_holder=body.card_holder,
            expiry=body.expiry,
            cvv=body.cvv,
            bank_name=body.bank_name,
            account_number=body.account_number,
            ifsc_code=body.ifsc_code,
        )
        if body.save_method:
            fm = _persist_funding_method(db, current_user.user_id, create_req)
            method_type = fm.method_type
            method_label = fm.label
            masked_source = fm.masked_identifier
            saved_item = _build_funding_item(fm)
        else:
            method_type = create_req.method_type
            if method_type == "upi":
                method_label = create_req.upi_id or "UPI"
                masked_source = method_label
            elif method_type == "card":
                last4 = (create_req.card_number or "")[-4:]
                brand = _card_brand(create_req.card_number or "")
                method_label = f"{brand} •••• {last4}"
                masked_source = f"•••• {last4}"
            else:
                last4 = (create_req.account_number or "")[-4:]
                bank = create_req.bank_name or "Bank"
                method_label = f"{bank} •••• {last4}"
                masked_source = f"A/C •••• {last4}"

    wallet.demo_balance += body.amount
    description = f"Added via {method_type.upper()} ({method_label})"

    txn_num = _next_txn_number(db)
    txn = Transaction(
        sender_id=None,
        receiver_id=current_user.user_id,
        amount=body.amount,
        txn_number=txn_num,
        idempotency_key=body.idempotency_key,
        txn_type="wallet_topup",
        description=description,
        status=TxnStatus.COMPLETED,
    )
    db.add(txn)
    db.flush()
    txn_ref = format_txn_ref(txn.txn_number, txn.txn_id)

    _write_audit(
        db,
        actor_id=current_user.user_id,
        event_type="wallet.add_funds",
        outcome="success",
        details={
            "txn_id": str(txn.txn_id),
            "txn_ref": txn_ref,
            "amount": str(body.amount),
            "method_type": method_type,
            "method_label": method_label,
            "balance_after": str(wallet.demo_balance),
        },
    )
    db.commit()
    db.refresh(txn)

    background_tasks.add_task(
        send_topup_email,
        to_email=current_user.email,
        full_name=current_user.display_name,
        amount=body.amount,
        balance_after=wallet.demo_balance,
        method_label=method_label,
        txn_id=txn_ref,
        created_at=txn.created_at,
    )

    return AddFundsResponse(
        txn_id=txn.txn_id,
        txn_ref=txn_ref,
        user_id=current_user.user_id,
        amount=body.amount,
        balance_after=wallet.demo_balance,
        method_type=method_type,
        method_label=method_label,
        masked_source=masked_source,
        saved_method=saved_item,
        created_at=txn.created_at,
    )


# ════════════════════════════════════════════════════════════
# 3. Universal Biometric Identification (Protected, Live Frame)
# ════════════════════════════════════════════════════════════

@app.post(
    "/api/v1/biometrics/identify",
    response_model=IdentifyResponse,
    tags=["biometrics"],
    summary="Identify a recipient across all consented registered users (excluding self)",
)
async def identify(
    image: UploadFile = File(..., description="Live camera frame (JPEG/PNG/BMP/WEBP)."),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> IdentifyResponse:
    """Validate frame quality & liveness, then match against universal biometric_templates."""
    raw = await image.read()
    if len(raw) > MAX_IMAGE_BYTES:
        raise _problem(
            status.HTTP_400_BAD_REQUEST,
            f"Image exceeds maximum allowed size of {MAX_IMAGE_BYTES // (1024*1024)} MB.",
            reason_code="IMAGE_TOO_LARGE",
        )

    frame = _decode_image(raw)
    pipeline = get_pipeline()

    quality_ok, quality_msg = pipeline.check_image_quality(frame)
    if not quality_ok:
        raise _problem(
            status.HTTP_400_BAD_REQUEST,
            f"Image quality check failed: {quality_msg}",
            reason_code="IMAGE_QUALITY_FAIL",
        )

    is_live, liveness_meta = pipeline.detect_and_check_liveness(frame)
    if not is_live:
        raise _problem(
            status.HTTP_400_BAD_REQUEST,
            f"Liveness check failed: {liveness_meta.get('reason', 'Unknown')}",
            reason_code="LIVENESS_FAIL",
        )

    aligned_face = liveness_meta.get("aligned_face", frame)
    try:
        query_emb: np.ndarray = _extract_embedding_robust(pipeline, aligned_face, frame, liveness_meta)
    except (RuntimeError, ValueError) as exc:
        raise _problem(
            status.HTTP_400_BAD_REQUEST,
            f"Could not extract a facial embedding: {exc}",
            reason_code="EMBEDDING_FAIL",
        ) from exc

    candidates = _load_active_biometric_candidates(db)
    other_candidates = [c for c in candidates if c["user_id"] != current_user.user_id]

    if not other_candidates:
        # Still check if they scanned themselves
        self_match = pipeline.find_best_match(query_emb, candidates) if candidates else None
        if self_match is not None and self_match["user_id"] == current_user.user_id:
            raise _problem(
                status.HTTP_400_BAD_REQUEST,
                "You scanned your own face. Please capture a live photo of the recipient you want to pay.",
                reason_code="SELF_SCAN_NOT_ALLOWED",
            )
        _write_audit(
            db,
            actor_id=current_user.user_id,
            event_type="face.identify",
            outcome="no_templates",
            details={"reason": "No other consented recipients enrolled."},
        )
        db.commit()
        raise _problem(
            status.HTTP_404_NOT_FOUND,
            "No other registered users with active biometric consent found.",
            reason_code="NO_ENROLLED_USERS",
        )

    # Check overall best match first to detect accidental self-scans cleanly
    overall_match = pipeline.find_best_match(query_emb, candidates)
    if overall_match is not None and overall_match["user_id"] == current_user.user_id:
        _write_audit(
            db,
            actor_id=current_user.user_id,
            event_type="face.identify",
            outcome="self_scan_rejected",
            details={"confidence": round(float(overall_match["similarity"]), 4)},
        )
        db.commit()
        raise _problem(
            status.HTTP_400_BAD_REQUEST,
            "You scanned your own face. Please capture a live photo of the recipient you want to pay.",
            reason_code="SELF_SCAN_NOT_ALLOWED",
        )

    match = pipeline.find_best_match(query_emb, other_candidates)
    if match is None:
        _write_audit(
            db,
            actor_id=current_user.user_id,
            event_type="face.identify",
            outcome="no_match",
            details={"candidates_checked": len(other_candidates)},
        )
        db.commit()
        raise _problem(
            status.HTTP_404_NOT_FOUND,
            "No registered recipient matched this face above the confidence threshold.",
            reason_code="NO_MATCH",
        )

    matched_user_id: uuid.UUID = match["user_id"]
    confidence: float = float(match["similarity"])
    scan_token = create_scan_token(
        matched_user_id,
        confidence,
        payer_id=current_user.user_id,
    )

    _write_audit(
        db,
        actor_id=current_user.user_id,
        event_type="face.identify",
        outcome="success",
        details={
            "matched_user_id": str(matched_user_id),
            "confidence": round(confidence, 4),
            "candidates_checked": len(other_candidates),
            "scan_token_issued": True,
        },
    )
    db.commit()

    return IdentifyResponse(
        user_id=matched_user_id,
        display_name=match["display_name"],
        masked_id=mask_user_id(matched_user_id),
        handle=mask_handle(match["display_name"], matched_user_id),
        confidence=confidence,
        liveness_verified=True,
        scan_token=scan_token,
    )


# ════════════════════════════════════════════════════════════
# 4. Atomic Transfer (Protected, Mandatory Scan Token + 4-Digit PIN)
# ════════════════════════════════════════════════════════════

@app.post(
    "/api/v1/wallet/transfer",
    response_model=TransferResponse,
    tags=["wallet"],
    summary="Transfer funds after live face capture, recipient confirmation, and PIN",
)
def transfer(
    body: TransferRequest,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TransferResponse:
    sender_id = current_user.user_id
    if sender_id == body.receiver_id:
        raise _problem(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "You cannot transfer funds to yourself.",
            reason_code="SELF_TRANSFER_NOT_ALLOWED",
        )

    # ── 1. PIN lockout + verification ────────────────────────
    locked, retry_after = is_pin_locked(sender_id, db=db)
    if locked:
        _write_audit(
            db,
            actor_id=sender_id,
            event_type="payment.pin_lockout",
            outcome="blocked",
            details={"retry_after_seconds": retry_after},
        )
        db.commit()
        raise _problem(
            status.HTTP_429_TOO_MANY_REQUESTS,
            f"PIN locked after repeated invalid attempts. Try again in {retry_after} seconds.",
            reason_code="PIN_LOCKED",
        )

    if not verify_pin(
        sender_id,
        body.auth_pin,
        db=db,
        user_pin_hash=current_user.pin_hash,
    ):
        now_locked, remaining, retry_secs = record_pin_failure(sender_id, db=db)
        _write_audit(
            db,
            actor_id=sender_id,
            event_type="payment.authorize",
            outcome="pin_locked" if now_locked else "pin_rejected",
            details={"remaining_attempts": remaining},
        )
        db.commit()
        if now_locked:
            background_tasks.add_task(
                send_security_alert_email,
                to_email=current_user.email,
                full_name=current_user.display_name,
                alert_title="Payment PIN Temporarily Locked",
                alert_subtitle="5 invalid Payment PIN attempts during a transfer triggered a temporary lockout.",
                badge_text="Security Lockout",
                highlight_label="Lockout Duration",
                highlight_value=f"{retry_secs} seconds",
                details=[
                    ("Account Holder", current_user.display_name),
                    ("Attempted Amount", f"₹{body.amount:,.2f}"),
                    ("Event", "Transfer PIN Lockout"),
                ],
                is_critical=True,
            )
            raise _problem(
                status.HTTP_429_TOO_MANY_REQUESTS,
                f"Too many failed PIN attempts. Wallet PIN locked for {retry_secs} seconds.",
                reason_code="PIN_LOCKED",
            )
        raise _problem(
            status.HTTP_400_BAD_REQUEST,
            f"Incorrect 4-digit Payment PIN ({remaining} attempt(s) remaining).",
            reason_code="INVALID_PIN",
        )

    reset_pin_failures(sender_id, db=db)

    # ── 2. Idempotency check ─────────────────────────────────
    existing_txn: Optional[Transaction] = db.execute(
        select(Transaction).where(Transaction.idempotency_key == body.idempotency_key)
    ).scalar_one_or_none()

    if existing_txn is not None and existing_txn.sender_id == sender_id:
        sender_wallet = db.execute(
            select(Wallet).where(Wallet.user_id == sender_id)
        ).scalar_one_or_none()
        sender_balance_after = sender_wallet.demo_balance if sender_wallet else Decimal("0.00")

        return TransferResponse(
            txn_id=existing_txn.txn_id,
            txn_ref=format_txn_ref(existing_txn.txn_number, existing_txn.txn_id),
            sender_id=sender_id,
            receiver_id=body.receiver_id,
            amount=existing_txn.amount,
            sender_balance_after=sender_balance_after,
            status=existing_txn.status.value,
            idempotency_key=body.idempotency_key,
            message="Idempotent replay: original transaction returned.",
            idempotent_replay=True,
            security_checks={"idempotent_replay": True, "pin_verified": True},
        )

    # ── 2a. Mandatory single-use biometric scan-token check ──
    tok_ok, tok_msg = verify_scan_token(
        body.scan_token,
        body.receiver_id,
        expected_payer_id=sender_id,
        consume=True,
        db=db,
    )
    if not tok_ok:
        _write_audit(
            db,
            actor_id=sender_id,
            event_type="payment.scan_token",
            outcome="rejected",
            details={"reason": tok_msg, "receiver_id": str(body.receiver_id)},
        )
        db.commit()
        raise _problem(
            status.HTTP_403_FORBIDDEN,
            tok_msg,
            reason_code="INVALID_SCAN_TOKEN",
        )

    # ── 2b. Pre-transfer risk evaluation ────────────────────
    try:
        is_allowed, risk_reasons, risk_score = _risk_engine.evaluate_transaction(
            sender_id=str(sender_id),
            receiver_id=str(body.receiver_id),
            amount=float(body.amount),
            db=db,
        )
    except ValueError as exc:
        raise _problem(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            str(exc),
            reason_code="RISK_VALIDATION_ERROR",
        ) from exc

    if risk_reasons:
        _risk_engine.log_audit_event(
            db,
            actor_id=str(sender_id),
            event_type="risk.evaluation",
            outcome="blocked" if not is_allowed else "flagged",
            details={
                "reasons": risk_reasons,
                "risk_score": risk_score,
                "receiver_id": str(body.receiver_id),
                "amount": str(body.amount),
            },
        )

    if not is_allowed:
        background_tasks.add_task(
            send_security_alert_email,
            to_email=current_user.email,
            full_name=current_user.display_name,
            alert_title="Transfer Blocked by Risk Engine",
            alert_subtitle="An attempted payment was stopped by automated fraud protection rules.",
            badge_text="Risk Engine Block",
            highlight_label="Blocked Amount",
            highlight_value=f"₹{body.amount:,.2f}",
            details=[
                ("Account Holder", current_user.display_name),
                ("Reason", "; ".join(risk_reasons)),
                ("Risk Score", f"{risk_score:.2f}"),
            ],
            is_critical=True,
        )
        raise _problem(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"Transaction blocked by risk engine: {'; '.join(risk_reasons)}.",
            reason_code="RISK_BLOCKED",
        )

    # ── 3. Load & lock wallets + verify active users/consent ─
    sender_wallet: Optional[Wallet] = db.execute(
        select(Wallet).where(Wallet.user_id == sender_id).with_for_update()
    ).scalar_one_or_none()
    receiver_wallet: Optional[Wallet] = db.execute(
        select(Wallet).where(Wallet.user_id == body.receiver_id).with_for_update()
    ).scalar_one_or_none()

    if sender_wallet is None:
        raise _problem(status.HTTP_404_NOT_FOUND, "Sender wallet not found.", reason_code="SENDER_NOT_FOUND")
    if receiver_wallet is None:
        raise _problem(status.HTTP_404_NOT_FOUND, "Recipient wallet not found.", reason_code="RECEIVER_NOT_FOUND")

    receiver_user: Optional[User] = db.get(User, body.receiver_id)
    if not _has_active_consent(db, sender_id):
        raise _problem(
            status.HTTP_400_BAD_REQUEST,
            "Your biometric consent has been revoked.",
            reason_code="SENDER_WALLET_INACTIVE",
        )
    if receiver_user is None or receiver_user.status != UserStatus.ACTIVE or not _has_active_consent(db, body.receiver_id):
        raise _problem(
            status.HTTP_400_BAD_REQUEST,
            "Recipient account is inactive or biometric consent has been revoked.",
            reason_code="RECEIVER_WALLET_INACTIVE",
        )

    if sender_wallet.status != WalletStatus.ACTIVE:
        raise _problem(
            status.HTTP_400_BAD_REQUEST,
            f"Your wallet is {sender_wallet.status.value} and cannot send funds.",
            reason_code="SENDER_WALLET_INACTIVE",
        )
    if sender_wallet.demo_balance < body.amount:
        raise _problem(
            status.HTTP_400_BAD_REQUEST,
            f"Insufficient balance. Available: ₹{sender_wallet.demo_balance:.2f}, Requested: ₹{body.amount:.2f}.",
            reason_code="INSUFFICIENT_BALANCE",
        )
    if receiver_wallet.status != WalletStatus.ACTIVE:
        raise _problem(
            status.HTTP_400_BAD_REQUEST,
            f"Recipient wallet is {receiver_wallet.status.value} and cannot receive funds.",
            reason_code="RECEIVER_WALLET_INACTIVE",
        )

    sender_wallet.demo_balance -= body.amount
    receiver_wallet.demo_balance += body.amount

    txn_num = _next_txn_number(db)
    txn = Transaction(
        sender_id=sender_id,
        receiver_id=body.receiver_id,
        amount=body.amount,
        txn_number=txn_num,
        idempotency_key=body.idempotency_key,
        txn_type="p2p_transfer",
        description=f"Face-to-Pay transfer to {receiver_user.display_name}",
        status=TxnStatus.COMPLETED,
    )
    db.add(txn)
    db.flush()
    txn_ref = format_txn_ref(txn.txn_number, txn.txn_id)

    security_checks = {
        "pin_verified": True,
        "scan_token_verified": True,
        "risk_checked": True,
        "risk_score": risk_score,
        "atomic_row_lock": True,
    }
    _write_audit(
        db,
        actor_id=sender_id,
        event_type="payment.transfer",
        outcome="success",
        details={
            "txn_id": str(txn.txn_id),
            "txn_ref": txn_ref,
            "receiver_id": str(body.receiver_id),
            "amount": str(body.amount),
            "sender_balance_after": str(sender_wallet.demo_balance),
            "idempotency_key": body.idempotency_key,
            "security_checks": security_checks,
        },
    )

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        logger.exception("DB integrity error during transfer: %s", exc)
        raise _problem(
            status.HTTP_409_CONFLICT,
            "A transaction with this idempotency_key was committed concurrently.",
            reason_code="IDEMPOTENCY_RACE",
        ) from exc

    sender_handle = mask_handle(current_user.display_name, sender_id)
    receiver_handle = mask_handle(receiver_user.display_name, body.receiver_id)

    background_tasks.add_task(
        send_transfer_debit_email,
        to_email=current_user.email,
        sender_name=current_user.display_name,
        recipient_name=receiver_user.display_name,
        recipient_handle=receiver_handle,
        amount=body.amount,
        remaining_balance=sender_wallet.demo_balance,
        txn_id=txn_ref,
        risk_warnings=risk_reasons,
        created_at=txn.created_at,
    )
    background_tasks.add_task(
        send_transfer_credit_email,
        to_email=receiver_user.email,
        recipient_name=receiver_user.display_name,
        sender_name=current_user.display_name,
        sender_handle=sender_handle,
        amount=body.amount,
        remaining_balance=receiver_wallet.demo_balance,
        txn_id=txn_ref,
        created_at=txn.created_at,
    )

    return TransferResponse(
        txn_id=txn.txn_id,
        txn_ref=txn_ref,
        sender_id=sender_id,
        receiver_id=body.receiver_id,
        amount=body.amount,
        sender_balance_after=sender_wallet.demo_balance,
        status=TxnStatus.COMPLETED.value,
        idempotency_key=body.idempotency_key,
        risk_warnings=risk_reasons,
        security_checks=security_checks,
    )


# ════════════════════════════════════════════════════════════
# 5. Consent Revocation (Authenticated User Only)
# ════════════════════════════════════════════════════════════

@app.post(
    "/api/v1/consent/revoke",
    response_model=RevokeResponse,
    tags=["consent"],
    summary="Revoke biometric consent and erase template for the signed-in user",
)
def revoke_consent(
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RevokeResponse:
    active_consents = db.execute(
        select(ConsentRecord)
        .where(
            (ConsentRecord.user_id == current_user.user_id)
            & (ConsentRecord.revoked_at.is_(None))
        )
    ).scalars().all()

    if not active_consents:
        raise _problem(
            status.HTTP_409_CONFLICT,
            "No active consent records found. Consent may already have been revoked.",
            reason_code="NO_ACTIVE_CONSENT",
        )

    now_utc = datetime.now(tz=timezone.utc)
    revoked_ids = []
    for consent in active_consents:
        consent.revoked_at = now_utc
        revoked_ids.append(consent.consent_id)

    template = db.execute(
        select(BiometricTemplate).where(BiometricTemplate.user_id == current_user.user_id)
    ).scalar_one_or_none()
    biometric_deleted = False
    if template is not None:
        db.delete(template)
        biometric_deleted = True

    wallet = db.execute(
        select(Wallet).where(Wallet.user_id == current_user.user_id)
    ).scalar_one_or_none()
    wallet_deactivated = False
    if wallet is not None and wallet.status != WalletStatus.CLOSED:
        wallet.status = WalletStatus.CLOSED
        wallet_deactivated = True

    delete_pin(current_user.user_id, db=db)

    _write_audit(
        db,
        actor_id=current_user.user_id,
        event_type="consent.revoke",
        outcome="success",
        details={
            "revoked_consent_ids": [str(c) for c in revoked_ids],
            "biometric_template_deleted": biometric_deleted,
            "wallet_deactivated": wallet_deactivated,
        },
    )

    try:
        db.commit()
    except Exception as exc:
        db.rollback()
        logger.exception("DB error during consent revocation: %s", exc)
        raise _problem(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "An unexpected error occurred while revoking consent.",
        ) from exc

    final_balance = wallet.demo_balance if wallet is not None else Decimal("0.00")
    background_tasks.add_task(
        send_security_alert_email,
        to_email=current_user.email,
        full_name=current_user.display_name,
        alert_title="Biometric Consent Revoked & Template Erased",
        alert_subtitle="Your encrypted facial template has been permanently erased and your wallet closed per GDPR request.",
        badge_text="Consent Revoked",
        highlight_label="Final Wallet Balance",
        highlight_value=f"₹{final_balance:,.2f}",
        details=[
            ("Account Holder", current_user.display_name),
            ("Facial Template Deleted", str(biometric_deleted)),
            ("Wallet Status", "Closed"),
            ("Revoked Records", str(len(revoked_ids))),
        ],
        is_critical=True,
    )

    return RevokeResponse(
        user_id=current_user.user_id,
        display_name=current_user.display_name,
        revoked_consent_ids=revoked_ids,
        biometric_template_deleted=biometric_deleted,
        wallet_deactivated=wallet_deactivated,
    )


# ════════════════════════════════════════════════════════════
# 6. Static Frontend SPA Serving (dist/)
# ════════════════════════════════════════════════════════════

if _DIST_DIR.exists() and (_DIST_DIR / "index.html").exists():
    _ASSETS_DIR = _DIST_DIR / "assets"
    if _ASSETS_DIR.exists():
        app.mount("/assets", StaticFiles(directory=str(_ASSETS_DIR)), name="assets")

    @app.get("/", include_in_schema=False)
    def serve_frontend_root():
        return FileResponse(str(_DIST_DIR / "index.html"))
