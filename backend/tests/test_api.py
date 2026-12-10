"""
Integration tests for Face-to-Pay v2 API endpoints:
  - Individual user registration (/auth/register) & biometric enrollment
  - Email / phone login (/auth/login) & JWT session revocation (/auth/logout)
  - Multi-method wallet funding (/wallet/funding-methods, /wallet/add-funds)
  - Universal biometric discovery excluding self (/biometrics/identify)
  - Mandatory scan-token + 4-digit PIN + risk-gated transfers (/wallet/transfer)
  - GDPR consent revocation (/consent/revoke)
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from unittest.mock import patch

import numpy as np
import pytest
from fastapi.testclient import TestClient

from backend.database import get_db
from backend.main import INITIAL_WALLET_BALANCE, app
from backend.risk_engine import RiskConfig, TransactionRiskEngine
import backend.security as security_mod
from backend.tests.conftest import _override_get_db

app.dependency_overrides[get_db] = _override_get_db

FAKE_EMBEDDING = np.random.rand(512).astype(np.float32)
FAKE_EMBEDDING /= np.linalg.norm(FAKE_EMBEDDING)


def _make_pipeline_mock(
    quality_ok: bool = True,
    is_live: bool = True,
    embedding: np.ndarray | None = None,
    match_result: dict | None = None,
    duplicate_result: dict | None = None,
):
    from unittest.mock import MagicMock

    mock = MagicMock()
    mock.is_model_ready = True
    mock.cfg.detection_model = "buffalo_l"
    mock.cfg.match_threshold = 0.65

    mock.check_image_quality.return_value = (
        quality_ok,
        "Image quality OK." if quality_ok else "Resolution too low.",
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
    mock.find_duplicate_match.return_value = duplicate_result
    return mock


@pytest.fixture(autouse=True)
def reset_pin_store():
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


def _fake_image_bytes() -> bytes:
    import cv2

    img = np.full((480, 640, 3), 128, dtype=np.uint8)
    _, buf = cv2.imencode(".jpg", img)
    return buf.tobytes()


_phone_counter = 9000000000


def _register_user(
    client: TestClient,
    *,
    full_name: str = "Alice Sharma",
    email: str | None = None,
    phone_number: str | None = None,
    password: str = "StrongPass123!",
    pin: str = "1234",
    consent_given: bool = True,
) -> dict:
    global _phone_counter
    _phone_counter += 1
    if email is None:
        email = f"{full_name.lower().replace(' ', '.')}.{_phone_counter}@example.com"
    if phone_number is None:
        phone_number = str(_phone_counter)

    mock_pipe = _make_pipeline_mock()
    with patch("backend.main.get_pipeline", return_value=mock_pipe):
        resp = client.post(
            "/api/v1/auth/register",
            data={
                "full_name": full_name,
                "email": email,
                "phone_number": phone_number,
                "password": password,
                "pin": pin,
                "consent_given": "true" if consent_given else "false",
            },
            files={"image": ("face.jpg", _fake_image_bytes(), "image/jpeg")},
        )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _auth_header(session: dict) -> dict:
    return {"Authorization": f"Bearer {session['access_token']}"}


def _add_funds(client: TestClient, session: dict, amount: str = "1000.00") -> dict:
    resp = client.post(
        "/api/v1/wallet/add-funds",
        headers=_auth_header(session),
        json={
            "amount": amount,
            "idempotency_key": str(uuid.uuid4()),
            "method_type": "upi",
            "upi_id": "alice@okaxis",
            "save_method": True,
        },
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _identify_receiver(client: TestClient, payer_session: dict, receiver_session: dict) -> str:
    r_user = receiver_session["user"]
    match_pipe = _make_pipeline_mock(
        match_result={
            "user_id": uuid.UUID(r_user["user_id"]),
            "display_name": r_user["full_name"],
            "similarity": 0.93,
        }
    )
    with patch("backend.main.get_pipeline", return_value=match_pipe):
        resp = client.post(
            "/api/v1/biometrics/identify",
            headers=_auth_header(payer_session),
            files={"image": ("scan.jpg", _fake_image_bytes(), "image/jpeg")},
        )
    assert resp.status_code == 200, resp.text
    return resp.json()["scan_token"]


class TestAuthAndRegistration:
    def test_register_returns_jwt_and_zero_balance_wallet(self, client):
        data = _register_user(client, full_name="Omkar Deshmukh", email="omkar@example.com")
        assert data["token_type"] == "bearer"
        assert data["access_token"]
        assert data["user"]["full_name"] == "Omkar Deshmukh"
        assert data["user"]["email"] == "omkar@example.com"
        assert Decimal(data["user"]["demo_balance"]) == INITIAL_WALLET_BALANCE
        assert data["user"]["consent_active"] is True

    def test_register_requires_consent(self, client):
        mock_pipe = _make_pipeline_mock()
        with patch("backend.main.get_pipeline", return_value=mock_pipe):
            resp = client.post(
                "/api/v1/auth/register",
                data={
                    "full_name": "Bob Test",
                    "email": "bob@example.com",
                    "phone_number": "9876543210",
                    "password": "Password123!",
                    "pin": "1234",
                    "consent_given": "false",
                },
                files={"image": ("face.jpg", _fake_image_bytes(), "image/jpeg")},
            )
        assert resp.status_code == 400
        assert resp.json()["reason_code"] == "CONSENT_REQUIRED"

    def test_duplicate_email_or_phone_returns_409(self, client):
        _register_user(client, full_name="First", email="dup@example.com", phone_number="9111111111")
        mock_pipe = _make_pipeline_mock()
        with patch("backend.main.get_pipeline", return_value=mock_pipe):
            resp = client.post(
                "/api/v1/auth/register",
                data={
                    "full_name": "Second",
                    "email": "dup@example.com",
                    "phone_number": "9222222222",
                    "password": "Password123!",
                    "pin": "1234",
                    "consent_given": "true",
                },
                files={"image": ("face.jpg", _fake_image_bytes(), "image/jpeg")},
            )
        assert resp.status_code == 409
        assert resp.json()["reason_code"] == "ACCOUNT_EXISTS"

    def test_email_domain_typo_rejected(self, client):
        mock_pipe = _make_pipeline_mock()
        with patch("backend.main.get_pipeline", return_value=mock_pipe):
            resp = client.post(
                "/api/v1/auth/register",
                data={
                    "full_name": "Typo User",
                    "email": "user@gmai.com",
                    "phone_number": "9444444444",
                    "password": "Password123!",
                    "pin": "1234",
                    "consent_given": "true",
                },
                files={"image": ("face.jpg", _fake_image_bytes(), "image/jpeg")},
            )
        assert resp.status_code == 400
        assert resp.json()["reason_code"] == "INVALID_EMAIL"
        assert "@gmail.com" in resp.json()["detail"]

    def test_duplicate_face_registration_blocked(self, client):
        from backend.face_pipeline import BiometricPipeline

        first = _register_user(
            client,
            full_name="Original Face",
            email="origface@example.com",
            phone_number="9333333331",
        )
        # Use real cosine-similarity duplicate detector against stored FAKE_EMBEDDING
        real_pipe = BiometricPipeline()
        mock_pipe = _make_pipeline_mock(embedding=FAKE_EMBEDDING)
        mock_pipe.find_duplicate_match.side_effect = real_pipe.find_duplicate_match

        with patch("backend.main.get_pipeline", return_value=mock_pipe):
            resp = client.post(
                "/api/v1/auth/register",
                data={
                    "full_name": "Double Entry",
                    "email": "double@example.com",
                    "phone_number": "9333333332",
                    "password": "Password123!",
                    "pin": "1234",
                    "consent_given": "true",
                },
                files={"image": ("face.jpg", _fake_image_bytes(), "image/jpeg")},
            )
        assert resp.status_code == 409
        assert resp.json()["reason_code"] == "FACE_ALREADY_REGISTERED"

        # After revoking consent (erasing biometric template), re-registration succeeds
        rev = client.post("/api/v1/consent/revoke", headers=_auth_header(first))
        assert rev.status_code == 200

        with patch("backend.main.get_pipeline", return_value=mock_pipe):
            rereg = client.post(
                "/api/v1/auth/register",
                data={
                    "full_name": "Reenrolled User",
                    "email": "reenroll@example.com",
                    "phone_number": "9333333333",
                    "password": "Password123!",
                    "pin": "1234",
                    "consent_given": "true",
                },
                files={"image": ("face.jpg", _fake_image_bytes(), "image/jpeg")},
            )
        assert rereg.status_code == 201

    def test_login_by_email_and_phone_and_logout_revokes_token(self, client):
        _register_user(
            client,
            full_name="Samiksha",
            email="sam@example.com",
            phone_number="9888877777",
            password="MySecretPassword1",
        )
        r_email = client.post(
            "/api/v1/auth/login",
            json={"identifier": "sam@example.com", "password": "MySecretPassword1"},
        )
        assert r_email.status_code == 200
        token = r_email.json()["access_token"]

        r_phone = client.post(
            "/api/v1/auth/login",
            json={"identifier": "9888877777", "password": "MySecretPassword1"},
        )
        assert r_phone.status_code == 200

        # Protected route works before logout
        me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert me.status_code == 200

        # Logout revokes token
        out = client.post("/api/v1/auth/logout", headers={"Authorization": f"Bearer {token}"})
        assert out.status_code == 200
        assert out.json()["logged_out"] is True

        me_after = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert me_after.status_code == 401
        assert me_after.json()["reason_code"] == "SESSION_REVOKED"

    def test_unauthenticated_requests_rejected(self, client):
        assert client.get("/api/v1/wallets/me/summary").status_code == 401
        assert client.post("/api/v1/wallet/add-funds", json={"amount": "10", "idempotency_key": "12345678", "method_type": "upi", "upi_id": "a@upi"}).status_code == 401


class TestWalletFunding:
    def test_add_funds_upi_card_netbanking_and_ledger_receipt(self, client):
        session = _register_user(client, full_name="Funder")
        headers = _auth_header(session)

        # 1. UPI
        r_upi = client.post(
            "/api/v1/wallet/add-funds",
            headers=headers,
            json={
                "amount": "500.00",
                "idempotency_key": str(uuid.uuid4()),
                "method_type": "upi",
                "upi_id": "funder@okicici",
                "save_method": True,
            },
        )
        assert r_upi.status_code == 200, r_upi.text
        assert Decimal(r_upi.json()["balance_after"]) == Decimal("500.00")

        # 2. Card
        r_card = client.post(
            "/api/v1/wallet/add-funds",
            headers=headers,
            json={
                "amount": "250.00",
                "idempotency_key": str(uuid.uuid4()),
                "method_type": "card",
                "card_number": "4111111111114242",
                "expiry": "12/28",
                "cvv": "123",
                "save_method": True,
            },
        )
        assert r_card.status_code == 200, r_card.text
        assert Decimal(r_card.json()["balance_after"]) == Decimal("750.00")
        assert "4242" in r_card.json()["method_label"]

        # 3. Net Banking
        r_nb = client.post(
            "/api/v1/wallet/add-funds",
            headers=headers,
            json={
                "amount": "250.00",
                "idempotency_key": str(uuid.uuid4()),
                "method_type": "netbanking",
                "bank_name": "HDFC Bank",
                "account_number": "123456789012",
                "ifsc_code": "HDFC0001234",
                "save_method": True,
            },
        )
        assert r_nb.status_code == 200, r_nb.text
        assert Decimal(r_nb.json()["balance_after"]) == Decimal("1000.00")

        summary = client.get("/api/v1/wallets/me/summary", headers=headers).json()
        assert len(summary["funding_methods"]) == 3
        assert len(summary["transactions"]) == 3
        assert all(t["direction"] == "credit" for t in summary["transactions"])


class TestBiometricIdentifyAndTransfer:
    def test_self_scan_rejected(self, client):
        payer = _register_user(client, full_name="SelfScanner")
        payer_id = uuid.UUID(payer["user"]["user_id"])
        self_pipe = _make_pipeline_mock(
            match_result={"user_id": payer_id, "display_name": "SelfScanner", "similarity": 0.99}
        )
        with patch("backend.main.get_pipeline", return_value=self_pipe):
            resp = client.post(
                "/api/v1/biometrics/identify",
                headers=_auth_header(payer),
                files={"image": ("face.jpg", _fake_image_bytes(), "image/jpeg")},
            )
        assert resp.status_code == 400
        assert resp.json()["reason_code"] == "SELF_SCAN_NOT_ALLOWED"

    def test_transfer_requires_scan_token_and_succeeds_end_to_end(self, client):
        payer = _register_user(client, full_name="PayerOne", pin="4321")
        recipient = _register_user(client, full_name="RecipientOne")
        _add_funds(client, payer, "1000.00")

        # Missing scan_token -> 422 validation error
        no_tok = client.post(
            "/api/v1/wallet/transfer",
            headers=_auth_header(payer),
            json={
                "receiver_id": recipient["user"]["user_id"],
                "amount": "100.00",
                "auth_pin": "4321",
                "idempotency_key": str(uuid.uuid4()),
            },
        )
        assert no_tok.status_code == 422

        # Live face scan issues single-use scan_token
        scan_token = _identify_receiver(client, payer, recipient)

        # Wrong PIN -> 400 INVALID_PIN
        bad_pin = client.post(
            "/api/v1/wallet/transfer",
            headers=_auth_header(payer),
            json={
                "receiver_id": recipient["user"]["user_id"],
                "amount": "100.00",
                "auth_pin": "9999",
                "idempotency_key": str(uuid.uuid4()),
                "scan_token": scan_token,
            },
        )
        assert bad_pin.status_code == 400
        assert bad_pin.json()["reason_code"] == "INVALID_PIN"

        # Valid PIN + valid scan_token -> 200
        ok = client.post(
            "/api/v1/wallet/transfer",
            headers=_auth_header(payer),
            json={
                "receiver_id": recipient["user"]["user_id"],
                "amount": "250.00",
                "auth_pin": "4321",
                "idempotency_key": str(uuid.uuid4()),
                "scan_token": scan_token,
            },
        )
        assert ok.status_code == 200, ok.text
        assert Decimal(ok.json()["sender_balance_after"]) == Decimal("750.00")
        assert ok.json()["security_checks"]["scan_token_verified"] is True
        assert ok.json()["txn_ref"].startswith("TXN-1000-")
        assert ok.json()["txn_ref"] != str(ok.json()["txn_id"])

        # Replaying scan_token fails with 403 INVALID_SCAN_TOKEN
        replay = client.post(
            "/api/v1/wallet/transfer",
            headers=_auth_header(payer),
            json={
                "receiver_id": recipient["user"]["user_id"],
                "amount": "50.00",
                "auth_pin": "4321",
                "idempotency_key": str(uuid.uuid4()),
                "scan_token": scan_token,
            },
        )
        assert replay.status_code == 403
        assert replay.json()["reason_code"] == "INVALID_SCAN_TOKEN"

    def test_duplicate_transfer_blocked_by_risk_engine(self, client):
        payer = _register_user(client, full_name="RiskPayer")
        recipient = _register_user(client, full_name="RiskRecipient")
        _add_funds(client, payer, "1000.00")

        t1 = _identify_receiver(client, payer, recipient)
        r1 = client.post(
            "/api/v1/wallet/transfer",
            headers=_auth_header(payer),
            json={
                "receiver_id": recipient["user"]["user_id"],
                "amount": "100.00",
                "auth_pin": "1234",
                "idempotency_key": str(uuid.uuid4()),
                "scan_token": t1,
            },
        )
        assert r1.status_code == 200

        t2 = _identify_receiver(client, payer, recipient)
        cfg = RiskConfig(duplicate_window_seconds=60, block_on_duplicate=True, velocity_max_transfers=99)
        with patch("backend.main._risk_engine", TransactionRiskEngine(config=cfg)):
            r2 = client.post(
                "/api/v1/wallet/transfer",
                headers=_auth_header(payer),
                json={
                    "receiver_id": recipient["user"]["user_id"],
                    "amount": "100.00",
                    "auth_pin": "1234",
                    "idempotency_key": str(uuid.uuid4()),
                    "scan_token": t2,
                },
            )
        assert r2.status_code == 422
        assert r2.json()["reason_code"] == "RISK_BLOCKED"

    def test_consent_revocation_erases_template_and_excludes_from_identify(self, client):
        payer = _register_user(client, full_name="ActivePayer")
        revoker = _register_user(client, full_name="RevokerUser")

        rev_resp = client.post("/api/v1/consent/revoke", headers=_auth_header(revoker))
        assert rev_resp.status_code == 200
        assert rev_resp.json()["biometric_template_deleted"] is True
        assert rev_resp.json()["wallet_deactivated"] is True

        # Revoker no longer has an active template
        match_pipe = _make_pipeline_mock(
            match_result={
                "user_id": uuid.UUID(revoker["user"]["user_id"]),
                "display_name": "RevokerUser",
                "similarity": 0.99,
            }
        )
        with patch("backend.main.get_pipeline", return_value=match_pipe):
            id_resp = client.post(
                "/api/v1/biometrics/identify",
                headers=_auth_header(payer),
                files={"image": ("scan.jpg", _fake_image_bytes(), "image/jpeg")},
            )
        assert id_resp.status_code == 404
        assert id_resp.json()["reason_code"] == "NO_ENROLLED_USERS"
