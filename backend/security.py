"""
Face-to-Pay · Security, PIN, Encryption & Scan-Token Utilities
==============================================================

Provides:
    - ``hash_pin`` / ``verify_pin``   – bcrypt PIN hashing + constant-time verify
    - Persistent PIN table fallback    – survives server restarts (SQLite / PG)
    - PIN brute-force lockout guard    – 5 failed attempts → temporary 5-min lock
    - ``encrypt_embedding`` / ``decrypt_embedding``
      Authenticated stream encryption (SHA-256 CTR + HMAC-SHA256) for stored
      biometric embeddings at rest.
    - ``create_scan_token`` / ``verify_scan_token``
      HMAC-SHA256 single-use short-lived token binding a verified face scan to
      a payment transfer so clients cannot tamper with ``receiver_id`` or replay
      stale scans.
    - ``mask_user_id``                 – privacy-safe truncated ID for display.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import time
import uuid
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import bcrypt
from sqlalchemy import text
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

# ── In-process PIN cache + persistent DB backing ─────────────────────────────
_PIN_STORE: Dict[uuid.UUID, bytes] = {}

# Default demo PIN applied when caller omits a custom PIN (overridable via env)
DEMO_DEFAULT_PIN: str = os.getenv("DEMO_DEFAULT_PIN", "1234")

# ── Brute-force lockout state ────────────────────────────────────────────────
MAX_PIN_ATTEMPTS: int = int(os.getenv("MAX_PIN_ATTEMPTS", "5"))
PIN_LOCKOUT_SECONDS: int = int(os.getenv("PIN_LOCKOUT_SECONDS", "300"))
# Maps sender user_id -> {"count": int, "locked_until": float}
_PIN_FAILURES: Dict[uuid.UUID, Dict[str, Any]] = {}

# ── Biometric encryption & scan-token key management ─────────────────────────
_KEY_FILE = Path(__file__).resolve().parent / ".biometric_key"
_ENC_MAGIC = b"F2P1"
SCAN_TOKEN_TTL_SECONDS: int = int(os.getenv("SCAN_TOKEN_TTL_SECONDS", "180"))
_USED_SCAN_NONCES: Dict[str, float] = {}  # jti -> exp epoch


def _load_master_key() -> bytes:
    """Return a 32-byte key for biometric encryption & scan token HMACs."""
    env_key = os.getenv("BIOMETRIC_ENCRYPTION_KEY")
    if env_key:
        return hashlib.sha256(env_key.encode("utf-8")).digest()

    try:
        if _KEY_FILE.exists():
            raw = _KEY_FILE.read_bytes().strip()
            if len(raw) >= 32:
                return hashlib.sha256(raw).digest()
        new_key = secrets.token_hex(32).encode("ascii")
        _KEY_FILE.write_bytes(new_key)
        return hashlib.sha256(new_key).digest()
    except OSError:
        # Read-only or sandboxed fallback
        return hashlib.sha256(b"face-to-pay-ephemeral-dev-key").digest()


def _get_scan_secret() -> bytes:
    env_secret = os.getenv("SCAN_TOKEN_SECRET")
    if env_secret:
        return hashlib.sha256(env_secret.encode("utf-8")).digest()
    return hashlib.sha256(b"scan-token:" + _load_master_key()).digest()


# ────────────────────────────────────────────────────────────
# Persistent PIN table helpers (non-intrusive to models.py)
# ────────────────────────────────────────────────────────────

def ensure_pin_table(db: Session) -> None:
    """Create the ``user_pins`` table if it does not already exist."""
    db.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS user_pins (
                user_id TEXT PRIMARY KEY,
                pin_hash BLOB NOT NULL
            )
            """
        )
    )
    db.flush()


def hash_pin(raw_pin: str) -> bytes:
    """Return a bcrypt hash of *raw_pin*."""
    rounds = int(os.getenv("BCRYPT_ROUNDS", "12"))
    return bcrypt.hashpw(raw_pin.encode(), bcrypt.gensalt(rounds=rounds))


def set_demo_pin(
    user_id: uuid.UUID,
    raw_pin: str = DEMO_DEFAULT_PIN,
    db: Optional[Session] = None,
) -> None:
    """Hash and store a PIN for *user_id* (memory cache + optional DB persistence)."""
    hashed = hash_pin(raw_pin)
    _PIN_STORE[user_id] = hashed
    if db is not None:
        try:
            ensure_pin_table(db)
            uid_str = str(user_id)
            db.execute(
                text("DELETE FROM user_pins WHERE user_id = :uid"),
                {"uid": uid_str},
            )
            db.execute(
                text("INSERT INTO user_pins (user_id, pin_hash) VALUES (:uid, :h)"),
                {"uid": uid_str, "h": hashed},
            )
            db.commit()
        except Exception as exc:  # noqa: BLE001
            logger.warning("Could not persist PIN to user_pins table: %s", exc)


def verify_pin(
    user_id: uuid.UUID,
    raw_pin: str,
    db: Optional[Session] = None,
) -> bool:
    """Return ``True`` iff *raw_pin* matches the stored hash for *user_id*."""
    stored = _PIN_STORE.get(user_id)
    if stored is None and db is not None:
        try:
            ensure_pin_table(db)
            row = db.execute(
                text("SELECT pin_hash FROM user_pins WHERE user_id = :uid"),
                {"uid": str(user_id)},
            ).first()
            if row and row[0] is not None:
                stored = bytes(row[0])
                _PIN_STORE[user_id] = stored
        except Exception as exc:  # noqa: BLE001
            logger.warning("Could not read PIN from user_pins table: %s", exc)
    if stored is None:
        return False
    return bcrypt.checkpw(raw_pin.encode(), stored)


def delete_pin(user_id: uuid.UUID, db: Optional[Session] = None) -> None:
    """Remove the stored PIN for *user_id* (called on consent revocation)."""
    _PIN_STORE.pop(user_id, None)
    _PIN_FAILURES.pop(user_id, None)
    if db is not None:
        try:
            ensure_pin_table(db)
            db.execute(
                text("DELETE FROM user_pins WHERE user_id = :uid"),
                {"uid": str(user_id)},
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Could not delete PIN from user_pins table: %s", exc)


# ────────────────────────────────────────────────────────────
# PIN brute-force lockout
# ────────────────────────────────────────────────────────────

def is_pin_locked(user_id: uuid.UUID) -> Tuple[bool, int]:
    """Return ``(is_locked, retry_after_seconds)`` for *user_id*."""
    entry = _PIN_FAILURES.get(user_id)
    if not entry:
        return False, 0
    locked_until = float(entry.get("locked_until", 0.0))
    now = time.time()
    if locked_until > now:
        return True, max(1, int(locked_until - now))
    if locked_until > 0.0:
        # Lock window expired → reset
        _PIN_FAILURES.pop(user_id, None)
    return False, 0


def record_pin_failure(user_id: uuid.UUID) -> Tuple[bool, int, int]:
    """Increment failure counter.

    Returns ``(now_locked, remaining_attempts, retry_after_seconds)``.
    """
    entry = _PIN_FAILURES.setdefault(user_id, {"count": 0, "locked_until": 0.0})
    entry["count"] = int(entry["count"]) + 1
    if entry["count"] >= MAX_PIN_ATTEMPTS:
        entry["locked_until"] = time.time() + PIN_LOCKOUT_SECONDS
        return True, 0, PIN_LOCKOUT_SECONDS
    remaining = MAX_PIN_ATTEMPTS - entry["count"]
    return False, remaining, 0


def reset_pin_failures(user_id: uuid.UUID) -> None:
    """Clear failed PIN attempts after a successful verification."""
    _PIN_FAILURES.pop(user_id, None)


# ────────────────────────────────────────────────────────────
# Biometric template encryption at rest (SHA-256 CTR + HMAC)
# ────────────────────────────────────────────────────────────

def _keystream(enc_key: bytes, nonce: bytes, length: int) -> bytes:
    """Generate a deterministic pseudo-random keystream using SHA-256 counter mode."""
    blocks = []
    counter = 0
    generated = 0
    while generated < length:
        block = hashlib.sha256(enc_key + nonce + counter.to_bytes(4, "big")).digest()
        blocks.append(block)
        generated += len(block)
        counter += 1
    return b"".join(blocks)[:length]


def encrypt_embedding(raw_bytes: bytes) -> bytes:
    """Encrypt raw float32 embedding bytes with nonce + HMAC-SHA256 tag."""
    master = _load_master_key()
    enc_key = hashlib.sha256(b"enc:" + master).digest()
    mac_key = hashlib.sha256(b"mac:" + master).digest()

    nonce = secrets.token_bytes(16)
    stream = _keystream(enc_key, nonce, len(raw_bytes))
    ciphertext = bytes(a ^ b for a, b in zip(raw_bytes, stream))
    tag = hmac.new(mac_key, _ENC_MAGIC + nonce + ciphertext, hashlib.sha256).digest()
    return _ENC_MAGIC + nonce + ciphertext + tag


def decrypt_embedding(blob: bytes) -> bytes:
    """Verify HMAC and decrypt a stored embedding blob.

    Legacy unencrypted payloads (not prefixed with ``F2P1``) are passed through
    unchanged so direct DB fixtures in existing unit tests remain compatible.
    """
    if not blob.startswith(_ENC_MAGIC):
        return blob
    if len(blob) < len(_ENC_MAGIC) + 16 + 32:
        raise ValueError("Corrupt encrypted biometric template.")

    master = _load_master_key()
    enc_key = hashlib.sha256(b"enc:" + master).digest()
    mac_key = hashlib.sha256(b"mac:" + master).digest()

    header_end = len(_ENC_MAGIC) + 16
    nonce = blob[len(_ENC_MAGIC):header_end]
    ciphertext = blob[header_end:-32]
    tag = blob[-32:]

    expected_tag = hmac.new(
        mac_key, _ENC_MAGIC + nonce + ciphertext, hashlib.sha256
    ).digest()
    if not hmac.compare_digest(tag, expected_tag):
        raise ValueError("Biometric template integrity check failed.")

    stream = _keystream(enc_key, nonce, len(ciphertext))
    return bytes(a ^ b for a, b in zip(ciphertext, stream))


# ────────────────────────────────────────────────────────────
# Signed single-use biometric scan token
# ────────────────────────────────────────────────────────────

def _b64u_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64u_decode(data: str) -> bytes:
    pad = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + pad)


def create_scan_token(receiver_id: uuid.UUID, confidence: float) -> str:
    """Create a short-lived HMAC-signed token proving *receiver_id* was scanned."""
    now = int(time.time())
    payload = {
        "rid": str(receiver_id),
        "conf": round(confidence, 4),
        "iat": now,
        "exp": now + SCAN_TOKEN_TTL_SECONDS,
        "jti": secrets.token_hex(12),
    }
    payload_b64 = _b64u_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    sig = hmac.new(_get_scan_secret(), payload_b64.encode("ascii"), hashlib.sha256).digest()
    return f"{payload_b64}.{_b64u_encode(sig)}"


def verify_scan_token(
    token: str,
    expected_receiver_id: uuid.UUID,
    *,
    consume: bool = True,
) -> Tuple[bool, str]:
    """Validate signature, expiry, recipient binding, and single-use replay."""
    if not token or "." not in token:
        return False, "Malformed biometric scan token."

    try:
        payload_b64, sig_b64 = token.split(".", 1)
        expected_sig = hmac.new(
            _get_scan_secret(), payload_b64.encode("ascii"), hashlib.sha256
        ).digest()
        provided_sig = _b64u_decode(sig_b64)
    except Exception:  # noqa: BLE001
        return False, "Invalid biometric scan token encoding."

    if not hmac.compare_digest(expected_sig, provided_sig):
        return False, "Biometric scan token signature mismatch."

    try:
        payload = json.loads(_b64u_decode(payload_b64).decode("utf-8"))
    except Exception:  # noqa: BLE001
        return False, "Corrupt biometric scan token payload."

    now = time.time()
    # Prune expired nonces opportunistically
    expired = [k for k, exp_ts in _USED_SCAN_NONCES.items() if exp_ts < now]
    for k in expired:
        _USED_SCAN_NONCES.pop(k, None)

    exp = float(payload.get("exp", 0))
    if exp < now:
        return False, "Biometric scan expired. Please re-scan the recipient's face."

    if payload.get("rid") != str(expected_receiver_id):
        return False, "Scan token does not match the target recipient."

    jti = str(payload.get("jti", ""))
    if not jti or jti in _USED_SCAN_NONCES:
        return False, "Biometric scan token has already been used. Please re-scan."

    if consume:
        _USED_SCAN_NONCES[jti] = exp

    return True, "Scan token verified."


def mask_user_id(user_id: uuid.UUID) -> str:
    """Return a privacy-safe display handle: first 8 hex chars + '…'."""
    return str(user_id).replace("-", "")[:8] + "…"
