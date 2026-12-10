"""
Face-to-Pay · FastAPI Application
==================================

Entry-point for the payment-simulation service and SPA web frontend.

Endpoints
---------
  POST /api/v1/auth/enroll              – biometric enrolment + wallet initialisation
  POST /api/v1/auth/verify-pin          – verify sender PIN to unlock UI session
  POST /api/v1/biometrics/identify      – face identification (liveness + matching + scan token)
  POST /api/v1/wallet/transfer          – risk-gated atomic simulated fund transfer
  POST /api/v1/consent/revoke           – GDPR-compliant consent & data revocation
  GET  /api/v1/wallets                  – list active enrolled wallets (masked)
  GET  /api/v1/wallets/{user_id}/summary – wallet balance, transactions & audit log

Run (dev)
---------
    uvicorn backend.main:app --reload --port 8000

Environment variables
---------------------
  DATABASE_URL      – PostgreSQL or SQLite DSN
  SQL_ECHO          – set to "1" to log every SQL statement
  DEMO_DEFAULT_PIN  – 4-8 digit numeric fallback PIN  (default: "1234")
  CONSENT_VERSION   – consent document version string  (default: "v1.0")
  MAX_IMAGE_BYTES   – max accepted upload size in bytes  (default: 10485760 = 10 MB)
"""

from __future__ import annotations

import logging
import os
import re
import uuid
from contextlib import asynccontextmanager
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, Optional

import cv2
import numpy as np
from fastapi import (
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
from fastapi.staticfiles import StaticFiles
from sqlalchemy import desc, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import backend.database as db_module
from backend.database import get_db
from backend.face_pipeline import get_pipeline
from backend.models import (
    AuditEvent,
    Base,
    BiometricTemplate,
    ConsentRecord,
    Transaction,
    TxnStatus,
    User,
    UserStatus,
    Wallet,
    WalletStatus,
)
from backend.risk_engine import TransactionRiskEngine
from backend.schemas import (
    AuditSummaryItem,
    EnrollResponse,
    IdentifyResponse,
    ProblemDetail,
    RevokeRequest,
    RevokeResponse,
    TransactionHistoryItem,
    TransferRequest,
    TransferResponse,
    VerifyPinRequest,
    VerifyPinResponse,
    WalletListItem,
    WalletListResponse,
    WalletSummaryResponse,
)
from backend.security import (
    DEMO_DEFAULT_PIN,
    create_scan_token,
    decrypt_embedding,
    delete_pin,
    encrypt_embedding,
    ensure_pin_table,
    is_pin_locked,
    mask_user_id,
    record_pin_failure,
    reset_pin_failures,
    set_demo_pin,
    verify_pin,
    verify_scan_token,
)

# Module-level singleton so thresholds are shared across requests
_risk_engine = TransactionRiskEngine()

# ────────────────────────────────────────────────────────────
# Config
# ────────────────────────────────────────────────────────────

CONSENT_VERSION: str = os.getenv("CONSENT_VERSION", "v1.0")
MAX_IMAGE_BYTES: int = int(os.getenv("MAX_IMAGE_BYTES", str(10 * 1024 * 1024)))  # 10 MB
INITIAL_WALLET_BALANCE = Decimal("1000.00")
_PIN_RE = re.compile(r"^\d{4,8}$")

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_DIST_DIR = _PROJECT_ROOT / "dist"

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO)


def _ensure_sqlite_schema() -> None:
    """Create ORM tables automatically on file-backed SQLite dev runs.

    For PostgreSQL, ensures the auxiliary security tables exist (core tables
    are managed by ``V001__face_to_pay_schema.sql``).
    """
    db_url = os.getenv("DATABASE_URL", db_module.DATABASE_URL)
    if db_url in ("sqlite://", "sqlite:///:memory:"):
        return

    if not db_url.startswith("sqlite"):
        with db_module.SessionLocal() as s:
            ensure_pin_table(s)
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

    # Also ensure persistent security tables exist
    with db_module.SessionLocal() as s:
        ensure_pin_table(s)
        s.commit()


# ────────────────────────────────────────────────────────────
# Lifespan (DB init + model warm-up)
# ────────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialise dev SQLite schema if needed and warm up BiometricPipeline."""
    _ensure_sqlite_schema()
    logger.info("Warming up BiometricPipeline …")
    get_pipeline()          # loads InsightFace models (or degrades gracefully)
    logger.info("BiometricPipeline ready.  model_ready=%s", get_pipeline().is_model_ready)
    yield
    logger.info("Face-to-Pay API shutting down.")


# ────────────────────────────────────────────────────────────
# App & Middleware
# ────────────────────────────────────────────────────────────

app = FastAPI(
    title="Face-to-Pay API",
    version="1.0.0",
    description=(
        "Payment simulation service with facial biometric identification. "
        "All biometric data is stored encrypted; consent is required for enrolment."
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
        "https://kvipul07.github.io",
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


# ────────────────────────────────────────────────────────────
# Custom exception handler → RFC 7807 JSON
# ────────────────────────────────────────────────────────────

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
        403: "Forbidden",
        404: "Not Found",
        409: "Conflict",
        422: "Unprocessable Entity",
        429: "Too Many Requests",
        500: "Internal Server Error",
    }
    return titles.get(code, "Error")


def _problem(status_code: int, detail: str, reason_code: str | None = None) -> HTTPException:
    """Build an HTTPException whose detail is a serialisable ProblemDetail dict."""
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
    """Decode raw upload bytes into a BGR ``np.ndarray``."""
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
    """Use pre-extracted aligned embedding from liveness when available, else extract."""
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
    """Append an audit event inside the current db session (no flush)."""
    db.add(
        AuditEvent(
            actor_id=actor_id,
            event_type=event_type,
            outcome=outcome,
            details=details,
        )
    )


def _has_active_consent(db: Session, user_id: uuid.UUID) -> bool:
    consent = db.execute(
        select(ConsentRecord)
        .where(
            (ConsentRecord.user_id == user_id)
            & (ConsentRecord.revoked_at.is_(None))
        )
        .limit(1)
    ).scalar_one_or_none()
    return consent is not None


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
# 1. POST /api/v1/auth/enroll
# ════════════════════════════════════════════════════════════

@app.post(
    "/api/v1/auth/enroll",
    response_model=EnrollResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["auth"],
    summary="Enrol a new user with facial biometrics",
    responses={
        400: {"model": ProblemDetail, "description": "Image quality / consent / PIN failure"},
        422: {"model": ProblemDetail, "description": "Validation error"},
        500: {"model": ProblemDetail, "description": "Internal error"},
    },
)
async def enroll(
    display_name: str = Form(
        ...,
        min_length=2,
        max_length=120,
        description="User's display name.",
    ),
    consent_given: bool = Form(
        ...,
        description="Must be true; explicit consent is required.",
    ),
    pin: Optional[str] = Form(
        default=None,
        description="Optional 4-8 digit security PIN (defaults to DEMO_DEFAULT_PIN).",
    ),
    image: UploadFile = File(..., description="Face photo (JPEG/PNG/BMP/WEBP)."),
    db: Session = Depends(get_db),
) -> EnrollResponse:
    """
    Enrol a new user into Face-to-Pay with encrypted biometric storage.
    """
    # ── 1. Consent & PIN validation ──────────────────────────
    if not consent_given:
        raise _problem(
            status.HTTP_400_BAD_REQUEST,
            "Explicit consent is required. Set consent_given=true to proceed.",
            reason_code="CONSENT_REQUIRED",
        )

    chosen_pin = (pin or "").strip() or DEMO_DEFAULT_PIN
    if not _PIN_RE.match(chosen_pin):
        raise _problem(
            status.HTTP_400_BAD_REQUEST,
            "Security PIN must be 4 to 8 numeric digits.",
            reason_code="INVALID_PIN_FORMAT",
        )

    # ── 2. Read & size-check image ──────────────────────────
    raw = await image.read()
    if len(raw) > MAX_IMAGE_BYTES:
        raise _problem(
            status.HTTP_400_BAD_REQUEST,
            f"Image exceeds maximum allowed size of {MAX_IMAGE_BYTES // (1024*1024)} MB.",
            reason_code="IMAGE_TOO_LARGE",
        )

    frame = _decode_image(raw)

    # ── 3. Quality gate ─────────────────────────────────────
    pipeline = get_pipeline()
    quality_ok, quality_msg = pipeline.check_image_quality(frame)
    if not quality_ok:
        raise _problem(
            status.HTTP_400_BAD_REQUEST,
            f"Image quality check failed: {quality_msg}",
            reason_code="IMAGE_QUALITY_FAIL",
        )

    # ── 4. Face detection + liveness ────────────────────────
    is_live, liveness_meta = pipeline.detect_and_check_liveness(frame)
    if not is_live:
        raise _problem(
            status.HTTP_400_BAD_REQUEST,
            f"Liveness check failed: {liveness_meta.get('reason', 'Unknown reason')}",
            reason_code="LIVENESS_FAIL",
        )

    # ── 5. Extract & encrypt embedding ──────────────────────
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

    raw_embedding_bytes: bytes = embedding.astype(np.float32).tobytes()
    encrypted_embedding_bytes: bytes = encrypt_embedding(raw_embedding_bytes)
    model_version: str = pipeline.cfg.detection_model

    # ── 6-8. Database writes (single transaction) ───────────
    try:
        user = User(display_name=display_name.strip(), status=UserStatus.ACTIVE)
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
            event_type="user.enroll",
            outcome="success",
            details={
                "display_name": display_name.strip(),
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

        # Persist bcrypt PIN hash (in-memory cache + user_pins table)
        set_demo_pin(user.user_id, chosen_pin, db=db)

    except IntegrityError as exc:
        db.rollback()
        logger.exception("DB integrity error during enrolment: %s", exc)
        raise _problem(
            status.HTTP_409_CONFLICT,
            "A database conflict occurred. The user may already be enrolled.",
            reason_code="DB_CONFLICT",
        ) from exc
    except Exception as exc:
        db.rollback()
        logger.exception("Unexpected error during enrolment: %s", exc)
        raise _problem(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "An unexpected error occurred during enrolment.",
        ) from exc

    return EnrollResponse(
        user_id=user.user_id,
        display_name=user.display_name,
        masked_id=mask_user_id(user.user_id),
        wallet_id=wallet.wallet_id,
        initial_balance=INITIAL_WALLET_BALANCE,
        consent_id=consent.consent_id,
    )


# ════════════════════════════════════════════════════════════
# 1b. POST /api/v1/auth/verify-pin
# ════════════════════════════════════════════════════════════

@app.post(
    "/api/v1/auth/verify-pin",
    response_model=VerifyPinResponse,
    tags=["auth"],
    summary="Verify payer PIN with brute-force protection",
)
def verify_payer_pin(
    body: VerifyPinRequest,
    db: Session = Depends(get_db),
) -> VerifyPinResponse:
    """Verify a user's PIN before unlocking their wallet session in the UI."""
    locked, retry_after = is_pin_locked(body.user_id, db=db)
    if locked:
        raise _problem(
            status.HTTP_429_TOO_MANY_REQUESTS,
            f"Too many incorrect PIN attempts. Try again in {retry_after} seconds.",
            reason_code="PIN_LOCKED",
        )

    user: User | None = db.get(User, body.user_id)
    wallet: Wallet | None = db.execute(
        select(Wallet).where(Wallet.user_id == body.user_id)
    ).scalar_one_or_none()

    if user is None or wallet is None or user.status != UserStatus.ACTIVE:
        raise _problem(
            status.HTTP_404_NOT_FOUND,
            "Active wallet not found for this user.",
            reason_code="USER_NOT_FOUND",
        )

    if not verify_pin(body.user_id, body.auth_pin, db=db):
        now_locked, remaining, retry_secs = record_pin_failure(body.user_id, db=db)
        _write_audit(
            db,
            actor_id=body.user_id,
            event_type="auth.verify_pin",
            outcome="locked" if now_locked else "rejected",
            details={"remaining_attempts": remaining},
        )
        db.commit()
        if now_locked:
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

    reset_pin_failures(body.user_id, db=db)
    return VerifyPinResponse(
        verified=True,
        user_id=user.user_id,
        display_name=user.display_name,
        masked_id=mask_user_id(user.user_id),
        demo_balance=wallet.demo_balance,
    )


# ════════════════════════════════════════════════════════════
# 2. POST /api/v1/biometrics/identify
# ════════════════════════════════════════════════════════════

@app.post(
    "/api/v1/biometrics/identify",
    response_model=IdentifyResponse,
    tags=["biometrics"],
    summary="Identify a recipient/payer by face",
    responses={
        400: {"model": ProblemDetail, "description": "Image / liveness rejection"},
        404: {"model": ProblemDetail, "description": "No matching enrolled user found"},
        422: {"model": ProblemDetail, "description": "Validation error"},
    },
)
async def identify(
    image: UploadFile = File(..., description="Live camera frame (JPEG/PNG/BMP/WEBP)."),
    db: Session = Depends(get_db),
) -> IdentifyResponse:
    """
    Identify a user from a live face frame and return a signed single-use scan token.
    """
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

    if not rows:
        _write_audit(
            db,
            actor_id=None,
            event_type="face.identify",
            outcome="no_templates",
            details={"reason": "No enrolled users with active consent."},
        )
        db.commit()
        raise _problem(
            status.HTTP_404_NOT_FOUND,
            "No enrolled users with active consent found in the system.",
            reason_code="NO_ENROLLED_USERS",
        )

    candidates = []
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
            continue

    match = pipeline.find_best_match(query_emb, candidates)

    if match is None:
        _write_audit(
            db,
            actor_id=None,
            event_type="face.identify",
            outcome="no_match",
            details={"candidates_checked": len(candidates)},
        )
        db.commit()
        raise _problem(
            status.HTTP_404_NOT_FOUND,
            "No enrolled face matched the supplied image above the confidence threshold.",
            reason_code="NO_MATCH",
        )

    matched_user_id: uuid.UUID = match["user_id"]
    confidence: float = match["similarity"]
    scan_token = create_scan_token(matched_user_id, confidence)

    _write_audit(
        db,
        actor_id=matched_user_id,
        event_type="face.identify",
        outcome="success",
        details={
            "confidence": round(confidence, 4),
            "candidates_checked": len(candidates),
            "scan_token_issued": True,
        },
    )
    db.commit()

    return IdentifyResponse(
        user_id=matched_user_id,
        display_name=match["display_name"],
        masked_id=mask_user_id(matched_user_id),
        confidence=confidence,
        liveness_verified=True,
        scan_token=scan_token,
    )


# ════════════════════════════════════════════════════════════
# 3. POST /api/v1/wallet/transfer
# ════════════════════════════════════════════════════════════

@app.post(
    "/api/v1/wallet/transfer",
    response_model=TransferResponse,
    tags=["wallet"],
    summary="Transfer demo credits between wallets",
    responses={
        400: {"model": ProblemDetail, "description": "PIN / balance / validation failure"},
        403: {"model": ProblemDetail, "description": "Scan token invalid, expired, or replayed"},
        404: {"model": ProblemDetail, "description": "Sender or receiver not found"},
        409: {"model": ProblemDetail, "description": "Idempotency key conflict"},
        422: {"model": ProblemDetail, "description": "Validation or risk-engine block"},
        429: {"model": ProblemDetail, "description": "PIN temporarily locked due to brute force"},
    },
)
def transfer(
    body: TransferRequest,
    db: Session = Depends(get_db),
) -> TransferResponse:
    """
    Atomic demo-credit transfer between two enrolled wallets with multi-layer security.
    """
    # ── 1. PIN lockout + verification ────────────────────────
    locked, retry_after = is_pin_locked(body.sender_id, db=db)
    if locked:
        _write_audit(
            db,
            actor_id=body.sender_id,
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

    if not verify_pin(body.sender_id, body.auth_pin, db=db):
        now_locked, remaining, retry_secs = record_pin_failure(body.sender_id, db=db)
        _write_audit(
            db,
            actor_id=body.sender_id,
            event_type="payment.authorize",
            outcome="pin_locked" if now_locked else "pin_rejected",
            details={
                "sender_id": str(body.sender_id),
                "remaining_attempts": remaining,
            },
        )
        db.commit()
        if now_locked:
            raise _problem(
                status.HTTP_429_TOO_MANY_REQUESTS,
                f"Too many failed PIN attempts. Wallet PIN locked for {retry_secs} seconds.",
                reason_code="PIN_LOCKED",
            )
        raise _problem(
            status.HTTP_400_BAD_REQUEST,
            f"Authentication PIN is incorrect ({remaining} attempt(s) remaining).",
            reason_code="INVALID_PIN",
        )

    reset_pin_failures(body.sender_id, db=db)

    # ── 2. Idempotency check ─────────────────────────────────
    existing_txn: Transaction | None = db.execute(
        select(Transaction).where(Transaction.idempotency_key == body.idempotency_key)
    ).scalar_one_or_none()

    if existing_txn is not None:
        sender_wallet = db.execute(
            select(Wallet).where(Wallet.user_id == body.sender_id)
        ).scalar_one_or_none()
        sender_balance_after = sender_wallet.demo_balance if sender_wallet else Decimal("0.00")

        return TransferResponse(
            txn_id=existing_txn.txn_id,
            sender_id=body.sender_id,
            receiver_id=body.receiver_id,
            amount=existing_txn.amount,
            sender_balance_after=sender_balance_after,
            status=existing_txn.status.value,
            idempotency_key=body.idempotency_key,
            message="Idempotent replay: original transaction returned.",
            idempotent_replay=True,
            security_checks={"idempotent_replay": True, "pin_verified": True},
        )

    # ── 2a. Signed biometric scan-token check (when provided) ──
    scan_token_verified = False
    if body.scan_token is not None:
        tok_ok, tok_msg = verify_scan_token(
            body.scan_token, body.receiver_id, consume=True, db=db
        )
        if not tok_ok:
            _write_audit(
                db,
                actor_id=body.sender_id,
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
        scan_token_verified = True

    # ── 2b. Pre-transfer risk evaluation ────────────────────
    try:
        is_allowed, risk_reasons, risk_score = _risk_engine.evaluate_transaction(
            sender_id=str(body.sender_id),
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
            actor_id=str(body.sender_id),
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
        raise _problem(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"Transaction blocked by risk engine: {'; '.join(risk_reasons)}.",
            reason_code="RISK_BLOCKED",
        )

    # ── 3. Load & lock wallets + verify active users/consent ─
    sender_wallet: Wallet | None = db.execute(
        select(Wallet)
        .where(Wallet.user_id == body.sender_id)
        .with_for_update()
    ).scalar_one_or_none()

    receiver_wallet: Wallet | None = db.execute(
        select(Wallet)
        .where(Wallet.user_id == body.receiver_id)
        .with_for_update()
    ).scalar_one_or_none()

    if sender_wallet is None:
        raise _problem(
            status.HTTP_404_NOT_FOUND,
            f"Sender wallet not found for user_id={body.sender_id}.",
            reason_code="SENDER_NOT_FOUND",
        )
    if receiver_wallet is None:
        raise _problem(
            status.HTTP_404_NOT_FOUND,
            f"Receiver wallet not found for user_id={body.receiver_id}.",
            reason_code="RECEIVER_NOT_FOUND",
        )

    sender_user: User | None = db.get(User, body.sender_id)
    receiver_user: User | None = db.get(User, body.receiver_id)

    if sender_user is None or sender_user.status != UserStatus.ACTIVE or not _has_active_consent(db, body.sender_id):
        raise _problem(
            status.HTTP_400_BAD_REQUEST,
            "Sender account is inactive or biometric consent has been revoked.",
            reason_code="SENDER_WALLET_INACTIVE",
        )
    if receiver_user is None or receiver_user.status != UserStatus.ACTIVE or not _has_active_consent(db, body.receiver_id):
        raise _problem(
            status.HTTP_400_BAD_REQUEST,
            "Recipient account is inactive or biometric consent has been revoked.",
            reason_code="RECEIVER_WALLET_INACTIVE",
        )

    # ── 4. Sender wallet checks ──────────────────────────────
    if sender_wallet.status != WalletStatus.ACTIVE:
        raise _problem(
            status.HTTP_400_BAD_REQUEST,
            f"Sender wallet is {sender_wallet.status.value} and cannot send funds.",
            reason_code="SENDER_WALLET_INACTIVE",
        )
    if sender_wallet.demo_balance < body.amount:
        raise _problem(
            status.HTTP_400_BAD_REQUEST,
            (
                f"Insufficient balance. "
                f"Available: {sender_wallet.demo_balance:.2f}, "
                f"Requested: {body.amount:.2f}."
            ),
            reason_code="INSUFFICIENT_BALANCE",
        )

    # ── 5. Receiver wallet check ─────────────────────────────
    if receiver_wallet.status != WalletStatus.ACTIVE:
        raise _problem(
            status.HTTP_400_BAD_REQUEST,
            f"Receiver wallet is {receiver_wallet.status.value} and cannot receive funds.",
            reason_code="RECEIVER_WALLET_INACTIVE",
        )

    # ── 6. Debit / credit ───────────────────────────────────
    sender_wallet.demo_balance -= body.amount
    receiver_wallet.demo_balance += body.amount

    # ── 7. Transaction record ────────────────────────────────
    txn = Transaction(
        sender_id=body.sender_id,
        receiver_id=body.receiver_id,
        amount=body.amount,
        idempotency_key=body.idempotency_key,
        status=TxnStatus.COMPLETED,
    )
    db.add(txn)
    db.flush()

    # ── 8. Audit event ───────────────────────────────────────
    security_checks = {
        "pin_verified": True,
        "scan_token_verified": scan_token_verified,
        "risk_checked": True,
        "risk_score": risk_score,
        "atomic_row_lock": True,
    }
    _write_audit(
        db,
        actor_id=body.sender_id,
        event_type="payment.transfer",
        outcome="success",
        details={
            "txn_id": str(txn.txn_id),
            "receiver_id": str(body.receiver_id),
            "amount": str(body.amount),
            "sender_balance_after": str(sender_wallet.demo_balance),
            "idempotency_key": body.idempotency_key,
            "security_checks": security_checks,
        },
    )

    # ── 9. Commit ────────────────────────────────────────────
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        logger.exception("DB integrity error during transfer: %s", exc)
        raise _problem(
            status.HTTP_409_CONFLICT,
            "A transaction with this idempotency_key was committed concurrently. "
            "Re-submit to retrieve the result.",
            reason_code="IDEMPOTENCY_RACE",
        ) from exc

    return TransferResponse(
        txn_id=txn.txn_id,
        sender_id=body.sender_id,
        receiver_id=body.receiver_id,
        amount=body.amount,
        sender_balance_after=sender_wallet.demo_balance,
        status=TxnStatus.COMPLETED.value,
        idempotency_key=body.idempotency_key,
        risk_warnings=risk_reasons,
        security_checks=security_checks,
    )


# ════════════════════════════════════════════════════════════
# 4. POST /api/v1/consent/revoke
# ════════════════════════════════════════════════════════════

@app.post(
    "/api/v1/consent/revoke",
    response_model=RevokeResponse,
    tags=["consent"],
    summary="Revoke biometric consent and erase all associated data",
    responses={
        404: {"model": ProblemDetail, "description": "User not found"},
        409: {"model": ProblemDetail, "description": "Consent already revoked / no active consent"},
        500: {"model": ProblemDetail, "description": "Internal error"},
    },
)
def revoke_consent(
    body: RevokeRequest,
    db: Session = Depends(get_db),
) -> RevokeResponse:
    """
    Revoke biometric consent for a user (GDPR right-to-erasure workflow).
    """
    from datetime import datetime, timezone

    user: User | None = db.get(User, body.user_id)
    if user is None:
        raise _problem(
            status.HTTP_404_NOT_FOUND,
            f"No user found with user_id={body.user_id}.",
            reason_code="USER_NOT_FOUND",
        )
    if user.status == UserStatus.DELETED:
        raise _problem(
            status.HTTP_409_CONFLICT,
            "User has already been deleted.",
            reason_code="USER_ALREADY_DELETED",
        )

    active_consents = db.execute(
        select(ConsentRecord)
        .where(
            (ConsentRecord.user_id == body.user_id)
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

    template: BiometricTemplate | None = db.execute(
        select(BiometricTemplate).where(BiometricTemplate.user_id == body.user_id)
    ).scalar_one_or_none()

    biometric_deleted = False
    if template is not None:
        db.delete(template)
        biometric_deleted = True

    wallet: Wallet | None = db.execute(
        select(Wallet).where(Wallet.user_id == body.user_id)
    ).scalar_one_or_none()

    wallet_deactivated = False
    if wallet is not None and wallet.status != WalletStatus.CLOSED:
        wallet.status = WalletStatus.CLOSED
        wallet_deactivated = True

    delete_pin(body.user_id, db=db)

    _write_audit(
        db,
        actor_id=body.user_id,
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

    return RevokeResponse(
        user_id=body.user_id,
        display_name=user.display_name,
        revoked_consent_ids=revoked_ids,
        biometric_template_deleted=biometric_deleted,
        wallet_deactivated=wallet_deactivated,
    )


# ════════════════════════════════════════════════════════════
# 5. Wallet & Ledger Read Endpoints (for UI)
# ════════════════════════════════════════════════════════════

@app.get(
    "/api/v1/wallets",
    response_model=WalletListResponse,
    tags=["wallet"],
    summary="List enrolled active wallets (privacy-masked)",
)
def list_wallets(db: Session = Depends(get_db)) -> WalletListResponse:
    """Return active enrolled users and their wallets for payer switching in the UI."""
    stmt = (
        select(User, Wallet)
        .join(Wallet, Wallet.user_id == User.user_id)
        .where(User.status == UserStatus.ACTIVE)
        .order_by(desc(User.created_at))
    )
    rows = db.execute(stmt).all()
    items = [
        WalletListItem(
            user_id=user.user_id,
            display_name=user.display_name,
            masked_id=mask_user_id(user.user_id),
            demo_balance=wallet.demo_balance,
            wallet_status=wallet.status.value,
            consent_active=_has_active_consent(db, user.user_id),
            created_at=user.created_at,
        )
        for user, wallet in rows
    ]
    return WalletListResponse(wallets=items)


@app.get(
    "/api/v1/wallets/{user_id}/summary",
    response_model=WalletSummaryResponse,
    tags=["wallet"],
    summary="Get wallet balance, recent transactions and security audit log",
)
def get_wallet_summary(
    user_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> WalletSummaryResponse:
    """Return live wallet state, ledger entries, and security audit trail."""
    user: User | None = db.get(User, user_id)
    wallet: Wallet | None = db.execute(
        select(Wallet).where(Wallet.user_id == user_id)
    ).scalar_one_or_none()
    if user is None or wallet is None:
        raise _problem(
            status.HTTP_404_NOT_FOUND,
            f"Wallet not found for user_id={user_id}.",
            reason_code="USER_NOT_FOUND",
        )

    txns = db.execute(
        select(Transaction)
        .where(
            or_(
                Transaction.sender_id == user_id,
                Transaction.receiver_id == user_id,
            )
        )
        .order_by(desc(Transaction.created_at))
        .limit(20)
    ).scalars().all()

    user_ids_to_lookup = {
        uid
        for t in txns
        for uid in (t.sender_id, t.receiver_id)
        if uid is not None and uid != user_id
    }
    name_map: Dict[uuid.UUID, str] = {}
    if user_ids_to_lookup:
        for u in db.execute(select(User).where(User.user_id.in_(user_ids_to_lookup))).scalars().all():
            name_map[u.user_id] = u.display_name

    history_items = []
    for t in txns:
        is_sent = t.sender_id == user_id
        other_id = t.receiver_id if is_sent else t.sender_id
        other_name = name_map.get(other_id, "Erased User") if other_id else "Erased User"
        other_masked = mask_user_id(other_id) if other_id else "erased…"
        history_items.append(
            TransactionHistoryItem(
                txn_id=t.txn_id,
                direction="sent" if is_sent else "received",
                counterparty_name=other_name,
                counterparty_masked_id=other_masked,
                amount=t.amount,
                status=t.status.value,
                created_at=t.created_at,
            )
        )

    audits = db.execute(
        select(AuditEvent)
        .where(AuditEvent.actor_id == user_id)
        .order_by(desc(AuditEvent.created_at))
        .limit(15)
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
        user_id=user.user_id,
        display_name=user.display_name,
        masked_id=mask_user_id(user.user_id),
        demo_balance=wallet.demo_balance,
        wallet_status=wallet.status.value,
        consent_active=_has_active_consent(db, user_id),
        transactions=history_items,
        audit_events=audit_items,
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
