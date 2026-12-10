"""
Unit & integration tests for Brevo transactional email notifications.
"""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

import backend.email_service as email_mod
from backend.tests.test_api import (
    _add_funds,
    _auth_header,
    _identify_receiver,
    _register_user,
)


class TestBrevoEmailService:
    def test_skips_cleanly_when_unconfigured(self, monkeypatch):
        monkeypatch.setenv("BREVO_API_KEY", "")
        monkeypatch.setenv("BREVO_SMTP_KEY", "")
        monkeypatch.setenv("BREVO_SMTP_LOGIN", "")
        monkeypatch.setenv("BREVO_SENDER_EMAIL", "")
        assert email_mod.is_email_configured() is False

        ok = email_mod.send_account_opened_email(
            to_email="omkar@example.com",
            full_name="Omkar",
            handle="omk***@facetopay",
            masked_id="12345678…",
            opening_balance=Decimal("0.00"),
        )
        assert ok is False

    def test_smtp_fallback_when_api_key_empty(self, monkeypatch):
        monkeypatch.setenv("BREVO_API_KEY", "")
        monkeypatch.setenv("BREVO_SMTP_HOST", "smtp-relay.brevo.com")
        monkeypatch.setenv("BREVO_SMTP_PORT", "587")
        monkeypatch.setenv("BREVO_SMTP_LOGIN", "c7baed001@smtp-brevo.com")
        monkeypatch.setenv("BREVO_SMTP_KEY", "xsmtpsib-test")
        monkeypatch.setenv("BREVO_SENDER_EMAIL", "kumarvipul00000@gmail.com")
        monkeypatch.setenv("EMAIL_ENABLED", "true")

        fake_smtp = MagicMock()
        fake_smtp.__enter__.return_value = fake_smtp
        with patch("backend.email_service.smtplib.SMTP", return_value=fake_smtp) as mock_smtp:
            ok = email_mod.send_topup_email(
                to_email="user@example.com",
                full_name="Vipul",
                amount=Decimal("500.00"),
                balance_after=Decimal("500.00"),
                method_label="vipul@okaxis",
                txn_id="txn-smtp-1",
            )
        assert ok is True
        mock_smtp.assert_called_once_with("smtp-relay.brevo.com", 587, timeout=12)
        fake_smtp.starttls.assert_called_once()
        fake_smtp.login.assert_called_once_with("c7baed001@smtp-brevo.com", "xsmtpsib-test")
        fake_smtp.send_message.assert_called_once()

    def test_posts_brevo_v3_payload_with_remaining_balance(self, monkeypatch):
        monkeypatch.setenv("BREVO_API_KEY", "xkeysib-test-key-123")
        monkeypatch.setenv("BREVO_SENDER_EMAIL", "alerts@facetopay.app")
        monkeypatch.setenv("BREVO_SENDER_NAME", "Face-to-Pay")
        monkeypatch.setenv("EMAIL_ENABLED", "true")

        fake_resp = MagicMock()
        fake_resp.status_code = 201

        with patch("backend.email_service.httpx.post", return_value=fake_resp) as mock_post:
            ok = email_mod.send_transfer_debit_email(
                to_email="payer@example.com",
                sender_name="Omkar",
                recipient_name="Adarsh",
                recipient_handle="ada***@facetopay",
                amount=Decimal("250.00"),
                remaining_balance=Decimal("750.00"),
                txn_id="txn-123",
                risk_warnings=["LARGE_AMOUNT advisory"],
            )

        assert ok is True
        assert mock_post.call_count == 1
        call_kwargs = mock_post.call_args.kwargs
        assert call_kwargs["headers"]["api-key"] == "xkeysib-test-key-123"
        body = call_kwargs["json"]
        assert body["sender"] == {"name": "Face-to-Pay", "email": "alerts@facetopay.app"}
        assert body["to"] == [{"email": "payer@example.com", "name": "Omkar"}]
        assert "₹250.00" in body["subject"]
        assert "₹750.00" in body["subject"]
        assert "₹750.00" in body["htmlContent"]
        assert "Adarsh" in body["htmlContent"]


class TestEndpointEmailTriggers:
    def test_register_topup_transfer_login_and_revoke_trigger_emails(self, monkeypatch):
        from backend.main import app
        client = TestClient(app, raise_server_exceptions=False)

        monkeypatch.setenv("BREVO_API_KEY", "xkeysib-test-key-123")
        monkeypatch.setenv("BREVO_SENDER_EMAIL", "alerts@facetopay.app")
        monkeypatch.setenv("EMAIL_ENABLED", "true")

        sent_payloads = []

        def fake_post(url, headers=None, json=None, timeout=None):
            sent_payloads.append({"url": url, "json": json})
            resp = MagicMock()
            resp.status_code = 201
            return resp

        with patch("backend.email_service.httpx.post", side_effect=fake_post):
            # 1. Register payer & recipient -> 2 account opening emails
            payer = _register_user(client, full_name="MailPayer", email="mailpayer@example.com", pin="1234")
            recipient = _register_user(client, full_name="MailReceiver", email="mailrecv@example.com", pin="1234")
            assert len(sent_payloads) == 2
            assert sent_payloads[0]["json"]["tags"] == ["account-opened"]
            assert "₹0.00" in sent_payloads[0]["json"]["htmlContent"]

            # 2. Add funds -> top-up email with updated balance
            _add_funds(client, payer, "1000.00")
            assert len(sent_payloads) == 3
            assert sent_payloads[2]["json"]["tags"] == ["wallet-topup"]
            assert "₹1,000.00" in sent_payloads[2]["json"]["subject"]

            # 3. Transfer -> debit email (₹700.00 remaining) + credit email (₹300.00 updated)
            import uuid
            scan_tok = _identify_receiver(client, payer, recipient)
            tr = client.post(
                "/api/v1/wallet/transfer",
                headers=_auth_header(payer),
                json={
                    "receiver_id": recipient["user"]["user_id"],
                    "amount": "300.00",
                    "auth_pin": "1234",
                    "idempotency_key": str(uuid.uuid4()),
                    "scan_token": scan_tok,
                },
            )
            assert tr.status_code == 200
            assert len(sent_payloads) == 5
            debit_mail = sent_payloads[3]["json"]
            credit_mail = sent_payloads[4]["json"]
            assert debit_mail["to"][0]["email"] == "mailpayer@example.com"
            assert "₹700.00" in debit_mail["subject"]
            assert "TXN-1000-" in debit_mail["htmlContent"]
            assert credit_mail["to"][0]["email"] == "mailrecv@example.com"
            assert "₹300.00" in credit_mail["subject"]
            assert "TXN-1000-" in credit_mail["htmlContent"]

            # 4. Revoke consent -> security alert email
            rev = client.post("/api/v1/consent/revoke", headers=_auth_header(recipient))
            assert rev.status_code == 200
            assert len(sent_payloads) == 6
            assert sent_payloads[5]["json"]["tags"] == ["security-alert"]
            assert "Biometric Consent Revoked" in sent_payloads[5]["json"]["subject"]
