"""
Integration tests for Face-to-Pay API endpoints.

Also covers:
  - TestTransferRisk: risk engine pre-transfer gating wired into /api/v1/wallet/transfer

Strategy
--------
- conftest.py sets DATABASE_URL=sqlite:// and patches backend.database before
  any imports, so no live PostgreSQL instance is required.
- The BiometricPipeline is mocked end-to-end so tests are fast and
  deterministic (no GPU, no model files required).
- PIN store is reset between tests via ``security._PIN_STORE.clear()``.

Run:
    pytest backend/tests/test_api.py -v
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import patch

import numpy as np
import pytest
from fastapi.testclient import TestClient

from backend.main import app, INITIAL_WALLET_BALANCE
from backend.database import get_db
import backend.security as security_mod
from backend.risk_engine import RiskConfig, TransactionRiskEngine


# ────────────────────────────────────────────────────────────
# Dependency override (conftest.py already sets this, but
# re-declare here for explicit clarity in test isolation)
# ────────────────────────────────────────────────────────────

from backend.tests.conftest import _override_get_db  # noqa: E402
app.dependency_overrides[get_db] = _override_get_db


# ────────────────────────────────────────────────────────────
# Pipeline mock helpers
# ────────────────────────────────────────────────────────────

FAKE_EMBEDDING = np.random.rand(512).astype(np.float32)
FAKE_EMBEDDING /= np.linalg.norm(FAKE_EMBEDDING)  # unit-length


def _make_pipeline_mock(
    quality_ok: bool = True,
    is_live: bool = True,
    embedding: np.ndarray | None = None,
    match_result: dict | None = None,
) -> "MagicMock":
    from unittest.mock import MagicMock
    mock = MagicMock()
    mock.is_model_ready = True
    mock.cfg.detection_model = "buffalo_l"
    mock.cfg.match_threshold = 0.65

    mock.check_image_quality.return_value = (
        quality_ok,
        "Image quality OK." if quality_ok else "Resolution too low: 10×10 (minimum 320×240).",
    )

    aligned = embedding if embedding is not None else FAKE_EMBEDDING
    mock.detect_and_check_liveness.return_value = (
        is_live,
        {"face_count": 1, "reason": "Live face verified.", "aligned_face": aligned}
        if is_live
        else {"face_count": 0, "reason": "No face detected in the frame."},
    )

    mock.extract_embedding.return_value = embedding if embedding is not None else FAKE_EMBEDDING
    mock.find_best_match.return_value = match_result

    return mock


# ────────────────────────────────────────────────────────────
# Pytest fixtures
# ────────────────────────────────────────────────────────────

@pytest.fixture(autouse=True)
def reset_pin_store():
    """Clear in-process PIN, lockout, and scan-token state between tests."""
    security_mod._PIN_STORE.clear()
    security_mod._PIN_FAILURES.clear()
    security_mod._USED_SCAN_NONCES.clear()
    yield
    security_mod._PIN_STORE.clear()
    security_mod._PIN_FAILURES.clear()
    security_mod._USED_SCAN_NONCES.clear()


@pytest.fixture()
def client() -> TestClient:
    return TestClient(app, raise_server_exceptions=False)


# ────────────────────────────────────────────────────────────
# Helpers
# ────────────────────────────────────────────────────────────

def _fake_image_bytes() -> bytes:
    """Return a minimal valid JPEG-like byte payload (mocked pipeline ignores content)."""
    import cv2
    img = np.full((480, 640, 3), 128, dtype=np.uint8)
    _, buf = cv2.imencode(".jpg", img)
    return buf.tobytes()


def _enroll_user(client: TestClient, name: str = "Alice") -> dict:
    """Enrol a user and return the JSON response dict."""
    mock_pipe = _make_pipeline_mock()
    with patch("backend.main.get_pipeline", return_value=mock_pipe):
        resp = client.post(
            "/api/v1/auth/enroll",
            data={"display_name": name, "consent_given": "true"},
            files={"image": ("face.jpg", _fake_image_bytes(), "image/jpeg")},
        )
    assert resp.status_code == 201, resp.text
    return resp.json()


# ════════════════════════════════════════════════════════════
# Tests: POST /api/v1/auth/enroll
# ════════════════════════════════════════════════════════════

class TestEnroll:
    def test_success_returns_201(self, client):
        data = _enroll_user(client)
        assert "user_id" in data
        assert data["display_name"] == "Alice"
        assert Decimal(data["initial_balance"]) == INITIAL_WALLET_BALANCE
        assert "wallet_id" in data
        assert "consent_id" in data

    def test_consent_false_returns_400(self, client):
        resp = client.post(
            "/api/v1/auth/enroll",
            data={"display_name": "Bob", "consent_given": "false"},
            files={"image": ("f.jpg", _fake_image_bytes(), "image/jpeg")},
        )
        assert resp.status_code == 400
        assert resp.json()["reason_code"] == "CONSENT_REQUIRED"

    def test_bad_image_returns_400(self, client):
        mock_pipe = _make_pipeline_mock()
        with patch("backend.main.get_pipeline", return_value=mock_pipe):
            resp = client.post(
                "/api/v1/auth/enroll",
                data={"display_name": "Eve", "consent_given": "true"},
                files={"image": ("bad.jpg", b"not an image", "image/jpeg")},
            )
        assert resp.status_code == 400
        assert resp.json()["reason_code"] == "INVALID_IMAGE"

    def test_quality_fail_returns_400(self, client):
        mock_pipe = _make_pipeline_mock(quality_ok=False)
        with patch("backend.main.get_pipeline", return_value=mock_pipe):
            resp = client.post(
                "/api/v1/auth/enroll",
                data={"display_name": "Eve", "consent_given": "true"},
                files={"image": ("face.jpg", _fake_image_bytes(), "image/jpeg")},
            )
        assert resp.status_code == 400
        assert resp.json()["reason_code"] == "IMAGE_QUALITY_FAIL"

    def test_liveness_fail_returns_400(self, client):
        mock_pipe = _make_pipeline_mock(is_live=False)
        with patch("backend.main.get_pipeline", return_value=mock_pipe):
            resp = client.post(
                "/api/v1/auth/enroll",
                data={"display_name": "Eve", "consent_given": "true"},
                files={"image": ("face.jpg", _fake_image_bytes(), "image/jpeg")},
            )
        assert resp.status_code == 400
        assert resp.json()["reason_code"] == "LIVENESS_FAIL"


# ════════════════════════════════════════════════════════════
# Tests: POST /api/v1/biometrics/identify
# ════════════════════════════════════════════════════════════

class TestIdentify:
    def test_no_enrolled_users_returns_404(self, client):
        mock_pipe = _make_pipeline_mock()
        with patch("backend.main.get_pipeline", return_value=mock_pipe):
            resp = client.post(
                "/api/v1/biometrics/identify",
                files={"image": ("face.jpg", _fake_image_bytes(), "image/jpeg")},
            )
        assert resp.status_code == 404
        assert resp.json()["reason_code"] == "NO_ENROLLED_USERS"

    def test_no_match_returns_404(self, client):
        # Enrol a user then identify with a mock that returns no match
        enroll_data = _enroll_user(client, name="Charlie")

        no_match_pipe = _make_pipeline_mock(match_result=None)
        with patch("backend.main.get_pipeline", return_value=no_match_pipe):
            resp = client.post(
                "/api/v1/biometrics/identify",
                files={"image": ("face.jpg", _fake_image_bytes(), "image/jpeg")},
            )
        assert resp.status_code == 404
        assert resp.json()["reason_code"] == "NO_MATCH"

    def test_match_returns_candidate(self, client):
        enroll_data = _enroll_user(client, name="Diana")
        user_id = uuid.UUID(enroll_data["user_id"])

        match_result = {
            "user_id": user_id,
            "display_name": "Diana",
            "similarity": 0.92,
        }
        match_pipe = _make_pipeline_mock(match_result=match_result)
        with patch("backend.main.get_pipeline", return_value=match_pipe):
            resp = client.post(
                "/api/v1/biometrics/identify",
                files={"image": ("face.jpg", _fake_image_bytes(), "image/jpeg")},
            )
        assert resp.status_code == 200
        body = resp.json()
        assert body["user_id"] == str(user_id)
        assert body["display_name"] == "Diana"
        assert body["confidence"] == 0.92
        assert body["masked_id"].endswith("…")

    def test_liveness_fail_returns_400(self, client):
        mock_pipe = _make_pipeline_mock(is_live=False)
        with patch("backend.main.get_pipeline", return_value=mock_pipe):
            resp = client.post(
                "/api/v1/biometrics/identify",
                files={"image": ("face.jpg", _fake_image_bytes(), "image/jpeg")},
            )
        assert resp.status_code == 400
        assert resp.json()["reason_code"] == "LIVENESS_FAIL"


# ════════════════════════════════════════════════════════════
# Tests: POST /api/v1/wallet/transfer
# ════════════════════════════════════════════════════════════

class TestTransfer:
    def _enroll_pair(self, client):
        sender = _enroll_user(client, name="Sender")
        receiver = _enroll_user(client, name="Receiver")
        return sender, receiver

    def _transfer(self, client, sender_id, receiver_id, amount="50.00",
                  pin="1234", idem_key=None):
        if idem_key is None:
            idem_key = str(uuid.uuid4())
        return client.post(
            "/api/v1/wallet/transfer",
            json={
                "sender_id": sender_id,
                "receiver_id": receiver_id,
                "amount": amount,
                "auth_pin": pin,
                "idempotency_key": idem_key,
            },
        )

    def test_successful_transfer(self, client):
        sender, receiver = self._enroll_pair(client)
        resp = self._transfer(client, sender["user_id"], receiver["user_id"])
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "completed"
        assert Decimal(body["sender_balance_after"]) == Decimal("950.00")
        assert body["idempotent_replay"] is False

    def test_wrong_pin_returns_400(self, client):
        sender, receiver = self._enroll_pair(client)
        resp = self._transfer(client, sender["user_id"], receiver["user_id"], pin="9999")
        assert resp.status_code == 400
        assert resp.json()["reason_code"] == "INVALID_PIN"

    def test_insufficient_balance_returns_400(self, client):
        sender, receiver = self._enroll_pair(client)
        resp = self._transfer(client, sender["user_id"], receiver["user_id"], amount="9999.99")
        assert resp.status_code == 400
        assert resp.json()["reason_code"] == "INSUFFICIENT_BALANCE"

    def test_idempotent_replay(self, client):
        sender, receiver = self._enroll_pair(client)
        idem = str(uuid.uuid4())
        r1 = self._transfer(client, sender["user_id"], receiver["user_id"], idem_key=idem)
        r2 = self._transfer(client, sender["user_id"], receiver["user_id"], idem_key=idem)
        assert r1.status_code == 200
        assert r2.status_code == 200
        assert r2.json()["idempotent_replay"] is True
        # Balance unchanged on second call
        assert r1.json()["sender_balance_after"] == r2.json()["sender_balance_after"]

    def test_sender_equals_receiver_returns_422(self, client):
        sender = _enroll_user(client, name="Self")
        resp = self._transfer(client, sender["user_id"], sender["user_id"])
        assert resp.status_code == 422

    def test_missing_receiver_returns_404(self, client):
        sender = _enroll_user(client, name="Lone")
        resp = self._transfer(client, sender["user_id"], str(uuid.uuid4()))
        assert resp.status_code == 404
        assert resp.json()["reason_code"] == "RECEIVER_NOT_FOUND"


# ════════════════════════════════════════════════════════════
# Tests: POST /api/v1/consent/revoke
# ════════════════════════════════════════════════════════════

class TestRevokeConsent:
    def test_successful_revocation(self, client):
        data = _enroll_user(client, name="Revoker")
        resp = client.post(
            "/api/v1/consent/revoke",
            json={"user_id": data["user_id"]},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["biometric_template_deleted"] is True
        assert body["wallet_deactivated"] is True
        assert len(body["revoked_consent_ids"]) == 1

    def test_unknown_user_returns_404(self, client):
        resp = client.post(
            "/api/v1/consent/revoke",
            json={"user_id": str(uuid.uuid4())},
        )
        assert resp.status_code == 404
        assert resp.json()["reason_code"] == "USER_NOT_FOUND"

    def test_double_revocation_returns_409(self, client):
        data = _enroll_user(client, name="DoubleRevoke")
        client.post("/api/v1/consent/revoke", json={"user_id": data["user_id"]})
        resp = client.post("/api/v1/consent/revoke", json={"user_id": data["user_id"]})
        assert resp.status_code == 409
        assert resp.json()["reason_code"] == "NO_ACTIVE_CONSENT"

    def test_after_revocation_identify_returns_404(self, client):
        """After revocation the user must not appear in identification results."""
        enroll_data = _enroll_user(client, name="GhostUser")
        client.post("/api/v1/consent/revoke", json={"user_id": enroll_data["user_id"]})

        # Even if pipeline claims a match, no consented templates remain
        match_result = {
            "user_id": uuid.UUID(enroll_data["user_id"]),
            "display_name": "GhostUser",
            "similarity": 0.99,
        }
        mock_pipe = _make_pipeline_mock(match_result=match_result)
        with patch("backend.main.get_pipeline", return_value=mock_pipe):
            resp = client.post(
                "/api/v1/biometrics/identify",
                files={"image": ("face.jpg", _fake_image_bytes(), "image/jpeg")},
            )
        # No consented templates → NO_ENROLLED_USERS
        assert resp.status_code == 404


# ════════════════════════════════════════════════════════════
# Tests: Risk engine pre-transfer gating (via /api/v1/wallet/transfer)
# ════════════════════════════════════════════════════════════

class TestTransferRisk:
    """Verify that the risk-engine rules are enforced by the transfer endpoint.

    We override ``backend.main._risk_engine`` with a tightly-configured
    ``TransactionRiskEngine`` instance so the rules fire at deterministic,
    test-friendly thresholds — no wall-clock timing required.

    Key threshold notes
    -------------------
    - Duplicate rule fires when an identical (sender, receiver, amount) COMPLETED
      or PENDING transaction exists within the window.
    - Velocity rule fires when ``transfer_count > velocity_max_transfers``
      (strictly greater-than), so with max=1 we need 2 prior completed transfers.
    - Large-amount is advisory-only (never sets is_allowed=False).
    """

    def _enroll_pair(self, client):
        sender = _enroll_user(client, name="RiskSender")
        receiver = _enroll_user(client, name="RiskReceiver")
        return sender, receiver

    def _do_transfer(self, client, sender_id, receiver_id, amount="10.00",
                     pin="1234", idem_key=None):
        """POST a transfer; returns the Response object."""
        return client.post(
            "/api/v1/wallet/transfer",
            json={
                "sender_id": sender_id,
                "receiver_id": receiver_id,
                "amount": amount,
                "auth_pin": pin,
                "idempotency_key": idem_key or str(uuid.uuid4()),
            },
        )

    # ── Rule 1: Duplicate block ───────────────────────────────────────────

    def test_duplicate_transfer_blocked(self, client):
        """Identical (sender, receiver, amount) within 60 s is blocked."""
        sender, receiver = self._enroll_pair(client)

        # First transfer succeeds (uses default engine)
        r1 = self._do_transfer(client, sender["user_id"], receiver["user_id"], amount="25.00")
        assert r1.status_code == 200

        # Second identical call uses an engine configured to block duplicates
        cfg = RiskConfig(
            duplicate_window_seconds=60,
            block_on_duplicate=True,
            velocity_max_transfers=99,   # effectively disabled
        )
        engine = TransactionRiskEngine(config=cfg)
        with patch("backend.main._risk_engine", engine):
            r2 = self._do_transfer(
                client, sender["user_id"], receiver["user_id"], amount="25.00"
            )

        assert r2.status_code == 422
        body = r2.json()
        assert body["reason_code"] == "RISK_BLOCKED"
        assert "duplicate" in body["detail"].lower()

    def test_duplicate_different_amount_allowed(self, client):
        """Same sender/receiver but different amount is NOT a duplicate."""
        sender, receiver = self._enroll_pair(client)
        self._do_transfer(client, sender["user_id"], receiver["user_id"], amount="10.00")

        cfg = RiskConfig(
            duplicate_window_seconds=60,
            block_on_duplicate=True,
            velocity_max_transfers=99,
        )
        engine = TransactionRiskEngine(config=cfg)
        with patch("backend.main._risk_engine", engine):
            r2 = self._do_transfer(
                client, sender["user_id"], receiver["user_id"], amount="20.00"
            )

        # Different amount → no duplicate → engine allows it
        assert r2.status_code == 200

    # ── Rule 2: Velocity block ────────────────────────────────────────────

    def test_velocity_exceeded_blocked_when_configured(self, client):
        """Sender exceeding the velocity limit is blocked when block_on_velocity=True.

        Velocity rule fires when transfer_count > velocity_max_transfers (strict >).
        With max=1 we need at least 2 existing COMPLETED transfers to trigger.
        We seed 2 transfers before patching so the third attempt is blocked.
        """
        sender, receiver = self._enroll_pair(client)

        # Seed 2 successful transfers under the default engine
        # (default engine has velocity_max_transfers=3 so these pass)
        self._do_transfer(client, sender["user_id"], receiver["user_id"],
                          amount="5.00", idem_key=str(uuid.uuid4()))
        self._do_transfer(client, sender["user_id"], receiver["user_id"],
                          amount="6.00", idem_key=str(uuid.uuid4()))

        # Now patch to a strict engine: max=1 → count(2) > 1 → velocity fires
        cfg = RiskConfig(
            velocity_max_transfers=1,
            velocity_window_seconds=120,
            block_on_velocity=True,
            duplicate_window_seconds=0,   # disable duplicate rule
        )
        engine = TransactionRiskEngine(config=cfg)
        with patch("backend.main._risk_engine", engine):
            r3 = self._do_transfer(client, sender["user_id"], receiver["user_id"],
                                   amount="7.00", idem_key=str(uuid.uuid4()))

        assert r3.status_code == 422
        body = r3.json()
        assert body["reason_code"] == "RISK_BLOCKED"
        assert "velocity" in body["detail"].lower()

    def test_velocity_flagged_not_blocked_by_default(self, client):
        """Velocity violations are only flagged (not blocked) under block_on_velocity=False."""
        sender, receiver = self._enroll_pair(client)

        # Seed 2 transfers so velocity rule fires (count=2 > max=1)
        self._do_transfer(client, sender["user_id"], receiver["user_id"],
                          amount="5.00", idem_key=str(uuid.uuid4()))
        self._do_transfer(client, sender["user_id"], receiver["user_id"],
                          amount="6.00", idem_key=str(uuid.uuid4()))

        cfg = RiskConfig(
            velocity_max_transfers=1,
            velocity_window_seconds=120,
            block_on_velocity=False,      # flag only → still returns 200
            duplicate_window_seconds=0,
        )
        engine = TransactionRiskEngine(config=cfg)
        with patch("backend.main._risk_engine", engine):
            r3 = self._do_transfer(client, sender["user_id"], receiver["user_id"],
                                   amount="7.00", idem_key=str(uuid.uuid4()))

        # Rule fired but not blocking → transfer succeeds
        assert r3.status_code == 200

    # ── Rule 3: Large-amount advisory flag ───────────────────────────────

    def test_large_amount_flagged_does_not_block(self, client):
        """Large-amount rule fires but never blocks; transfer still succeeds."""
        sender, receiver = self._enroll_pair(client)

        # 900 / 1000 = 90 % > 80 % threshold → rule fires as advisory
        cfg = RiskConfig(
            large_amount_balance_ratio=0.80,
            duplicate_window_seconds=0,
            velocity_max_transfers=99,
        )
        engine = TransactionRiskEngine(config=cfg)
        with patch("backend.main._risk_engine", engine):
            resp = self._do_transfer(
                client, sender["user_id"], receiver["user_id"], amount="900.00"
            )

        # Rule fired as advisory-only → transfer still succeeds
        assert resp.status_code == 200

    # ── Structured error body on block ───────────────────────────────────

    def test_blocked_response_has_structured_problem_detail(self, client):
        """Risk-blocked responses follow RFC 7807 ProblemDetail schema."""
        sender, receiver = self._enroll_pair(client)

        # Seed one transfer so duplicate rule can fire
        self._do_transfer(client, sender["user_id"], receiver["user_id"], amount="30.00")

        cfg = RiskConfig(
            duplicate_window_seconds=60,
            block_on_duplicate=True,
            velocity_max_transfers=99,
        )
        engine = TransactionRiskEngine(config=cfg)
        with patch("backend.main._risk_engine", engine):
            resp = self._do_transfer(
                client, sender["user_id"], receiver["user_id"], amount="30.00"
            )

        assert resp.status_code == 422
        body = resp.json()
        # RFC 7807 ProblemDetail required fields
        assert body["reason_code"] == "RISK_BLOCKED"
        assert body["status"] == 422
        assert "detail" in body
        assert "RISK_BLOCKED" in body.get("reason_code", "")

    # ── Idempotent replays bypass risk engine ─────────────────────────────

    def test_idempotent_replay_bypasses_risk_engine(self, client):
        """An idempotent replay is returned before risk evaluation is reached."""
        sender, receiver = self._enroll_pair(client)
        idem = str(uuid.uuid4())

        # First call: succeeds; second call with same key: idempotent replay
        r1 = self._do_transfer(client, sender["user_id"], receiver["user_id"],
                               amount="50.00", idem_key=idem)
        assert r1.status_code == 200

        # Now install a maximally restrictive engine: everything is blocked
        cfg = RiskConfig(
            duplicate_window_seconds=9999,
            block_on_duplicate=True,
            velocity_max_transfers=0,
            block_on_velocity=True,
        )
        engine = TransactionRiskEngine(config=cfg)
        with patch("backend.main._risk_engine", engine):
            # Same idempotency_key → replay is returned BEFORE risk evaluation
            r2 = self._do_transfer(client, sender["user_id"], receiver["user_id"],
                                   amount="50.00", idem_key=idem)

        assert r2.status_code == 200
        assert r2.json()["idempotent_replay"] is True


# ════════════════════════════════════════════════════════════
# Tests: Payment Security Hardening & Wallet UI APIs
# ════════════════════════════════════════════════════════════

class TestPaymentSecurityHardening:
    def test_custom_pin_on_enroll_and_verify_pin_endpoint(self, client):
        mock_pipe = _make_pipeline_mock()
        with patch("backend.main.get_pipeline", return_value=mock_pipe):
            resp = client.post(
                "/api/v1/auth/enroll",
                data={"display_name": "SecureUser", "consent_given": "true", "pin": "5678"},
                files={"image": ("face.jpg", _fake_image_bytes(), "image/jpeg")},
            )
        assert resp.status_code == 201
        user_id = resp.json()["user_id"]

        bad = client.post(
            "/api/v1/auth/verify-pin",
            json={"user_id": user_id, "auth_pin": "1234"},
        )
        assert bad.status_code == 400
        assert bad.json()["reason_code"] == "INVALID_PIN"

        good = client.post(
            "/api/v1/auth/verify-pin",
            json={"user_id": user_id, "auth_pin": "5678"},
        )
        assert good.status_code == 200
        assert good.json()["verified"] is True

    def test_pin_bruteforce_lockout_returns_429(self, client):
        sender = _enroll_user(client, name="LockSender")
        receiver = _enroll_user(client, name="LockReceiver")

        for _ in range(4):
            r = client.post(
                "/api/v1/wallet/transfer",
                json={
                    "sender_id": sender["user_id"],
                    "receiver_id": receiver["user_id"],
                    "amount": "10.00",
                    "auth_pin": "9999",
                    "idempotency_key": str(uuid.uuid4()),
                },
            )
            assert r.status_code == 400
            assert r.json()["reason_code"] == "INVALID_PIN"

        # 5th failure triggers lockout (429)
        r5 = client.post(
            "/api/v1/wallet/transfer",
            json={
                "sender_id": sender["user_id"],
                "receiver_id": receiver["user_id"],
                "amount": "10.00",
                "auth_pin": "9999",
                "idempotency_key": str(uuid.uuid4()),
            },
        )
        assert r5.status_code == 429
        assert r5.json()["reason_code"] == "PIN_LOCKED"

        # Even valid PIN is blocked while locked out
        r6 = client.post(
            "/api/v1/wallet/transfer",
            json={
                "sender_id": sender["user_id"],
                "receiver_id": receiver["user_id"],
                "amount": "10.00",
                "auth_pin": "1234",
                "idempotency_key": str(uuid.uuid4()),
            },
        )
        assert r6.status_code == 429
        assert r6.json()["reason_code"] == "PIN_LOCKED"

    def test_scan_token_bound_single_use_and_prevents_tampering(self, client):
        sender = _enroll_user(client, name="TokenSender")
        receiver = _enroll_user(client, name="TokenReceiver")
        other = _enroll_user(client, name="ThirdParty")

        # Identify receiver → receive signed scan_token
        match_pipe = _make_pipeline_mock(
            match_result={
                "user_id": uuid.UUID(receiver["user_id"]),
                "display_name": "TokenReceiver",
                "similarity": 0.91,
            }
        )
        with patch("backend.main.get_pipeline", return_value=match_pipe):
            id_resp = client.post(
                "/api/v1/biometrics/identify",
                files={"image": ("face.jpg", _fake_image_bytes(), "image/jpeg")},
            )
        assert id_resp.status_code == 200
        scan_token = id_resp.json()["scan_token"]
        assert scan_token

        # 1) Tampered receiver_id must fail with 403 INVALID_SCAN_TOKEN
        tamper = client.post(
            "/api/v1/wallet/transfer",
            json={
                "sender_id": sender["user_id"],
                "receiver_id": other["user_id"],
                "amount": "15.00",
                "auth_pin": "1234",
                "idempotency_key": str(uuid.uuid4()),
                "scan_token": scan_token,
            },
        )
        assert tamper.status_code == 403
        assert tamper.json()["reason_code"] == "INVALID_SCAN_TOKEN"

        # 2) Legitimate receiver succeeds and consumes the scan_token
        ok = client.post(
            "/api/v1/wallet/transfer",
            json={
                "sender_id": sender["user_id"],
                "receiver_id": receiver["user_id"],
                "amount": "15.00",
                "auth_pin": "1234",
                "idempotency_key": str(uuid.uuid4()),
                "scan_token": scan_token,
            },
        )
        assert ok.status_code == 200
        assert ok.json()["security_checks"]["scan_token_verified"] is True

        # 3) Replaying the same scan_token with a new idempotency key is rejected (403)
        replay = client.post(
            "/api/v1/wallet/transfer",
            json={
                "sender_id": sender["user_id"],
                "receiver_id": receiver["user_id"],
                "amount": "20.00",
                "auth_pin": "1234",
                "idempotency_key": str(uuid.uuid4()),
                "scan_token": scan_token,
            },
        )
        assert replay.status_code == 403
        assert replay.json()["reason_code"] == "INVALID_SCAN_TOKEN"

    def test_biometric_encryption_roundtrip(self):
        raw = FAKE_EMBEDDING.astype(np.float32).tobytes()
        encrypted = security_mod.encrypt_embedding(raw)
        assert encrypted != raw
        assert encrypted.startswith(b"F2P1")
        decrypted = security_mod.decrypt_embedding(encrypted)
        assert decrypted == raw

    def test_wallets_list_summary_and_frontend_root(self, client):
        u1 = _enroll_user(client, name="AliceWallet")
        u2 = _enroll_user(client, name="BobWallet")

        r_transfer = client.post(
            "/api/v1/wallet/transfer",
            json={
                "sender_id": u1["user_id"],
                "receiver_id": u2["user_id"],
                "amount": "40.00",
                "auth_pin": "1234",
                "idempotency_key": str(uuid.uuid4()),
            },
        )
        assert r_transfer.status_code == 200

        w_resp = client.get("/api/v1/wallets")
        assert w_resp.status_code == 200
        assert len(w_resp.json()["wallets"]) == 2

        sum_resp = client.get(f"/api/v1/wallets/{u1['user_id']}/summary")
        assert sum_resp.status_code == 200
        summary = sum_resp.json()
        assert Decimal(summary["demo_balance"]) == Decimal("960.00")
        assert len(summary["transactions"]) == 1
        assert summary["transactions"][0]["direction"] == "sent"

        home = client.get("/")
        assert home.status_code == 200
        assert "Face-to-Pay" in home.text
