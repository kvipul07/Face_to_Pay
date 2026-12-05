/**
 * Face-to-Pay · Real Backend API Client
 *
 * Connects the React UI to the FastAPI security & biometric backend:
 *   POST /api/v1/auth/enroll
 *   POST /api/v1/auth/verify-pin
 *   POST /api/v1/biometrics/identify
 *   POST /api/v1/wallet/transfer
 *   POST /api/v1/consent/revoke
 *   GET  /api/v1/wallets
 *   GET  /api/v1/wallets/{user_id}/summary
 */

const API_BASE = import.meta.env.VITE_API_BASE || '';

export class ApiError extends Error {
  constructor(message, { status = 500, reasonCode = null } = {}) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.reasonCode = reasonCode;
  }
}

async function parseResponse(resp) {
  let payload = null;
  try {
    payload = await resp.json();
  } catch {
    payload = null;
  }

  if (!resp.ok) {
    const detail =
      payload?.detail ||
      payload?.title ||
      `Request failed with status ${resp.status}`;
    const reasonCode = payload?.reason_code || null;
    throw new ApiError(
      typeof detail === 'string' ? detail : JSON.stringify(detail),
      { status: resp.status, reasonCode },
    );
  }
  return payload;
}

/* ── formatting helpers ──────────────────────────────────────── */

export function maskAccountId(raw) {
  if (!raw) return '****';
  if (raw.endsWith('…')) return raw;
  const clean = String(raw).replace(/-/g, '');
  if (clean.length <= 8) return clean;
  return `${clean.slice(0, 8)}…`;
}

export function formatCurrency(amount) {
  const num = Number(amount || 0);
  return new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency: 'USD',
    minimumFractionDigits: 2,
  }).format(num);
}

export function formatTimestamp(value) {
  const date = value instanceof Date ? value : new Date(value);
  return new Intl.DateTimeFormat('en-US', {
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(date);
}

/* ── API calls ───────────────────────────────────────────────── */

export async function getHealth() {
  const resp = await fetch(`${API_BASE}/health`);
  return parseResponse(resp);
}

export async function listWallets() {
  const resp = await fetch(`${API_BASE}/api/v1/wallets`);
  return parseResponse(resp);
}

export async function getWalletSummary(userId) {
  const resp = await fetch(`${API_BASE}/api/v1/wallets/${encodeURIComponent(userId)}/summary`);
  return parseResponse(resp);
}

export async function enrollUser({ displayName, consentGiven, pin, imageBlob }) {
  const form = new FormData();
  form.append('display_name', displayName.trim());
  form.append('consent_given', consentGiven ? 'true' : 'false');
  if (pin) {
    form.append('pin', pin);
  }
  form.append('image', imageBlob, 'enroll-face.jpg');

  const resp = await fetch(`${API_BASE}/api/v1/auth/enroll`, {
    method: 'POST',
    body: form,
  });
  return parseResponse(resp);
}

export async function verifyPayerPin({ userId, authPin }) {
  const resp = await fetch(`${API_BASE}/api/v1/auth/verify-pin`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ user_id: userId, auth_pin: authPin }),
  });
  return parseResponse(resp);
}

export async function identifyFace(imageBlob) {
  const form = new FormData();
  form.append('image', imageBlob, 'scan-frame.jpg');

  const resp = await fetch(`${API_BASE}/api/v1/biometrics/identify`, {
    method: 'POST',
    body: form,
  });
  const data = await parseResponse(resp);
  return {
    id: data.user_id,
    userId: data.user_id,
    displayName: data.display_name,
    maskedId: data.masked_id,
    confidence: data.confidence,
    livenessVerified: data.liveness_verified ?? true,
    scanToken: data.scan_token || null,
  };
}

export async function authorizePayment({
  senderId,
  receiverId,
  amount,
  pin,
  idempotencyKey,
  scanToken,
}) {
  const resp = await fetch(`${API_BASE}/api/v1/wallet/transfer`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      sender_id: senderId,
      receiver_id: receiverId,
      amount: Number(amount).toFixed(2),
      auth_pin: pin,
      idempotency_key: idempotencyKey,
      scan_token: scanToken || null,
    }),
  });
  const data = await parseResponse(resp);
  return {
    success: true,
    transactionRef: data.txn_id,
    amount: Number(data.amount),
    senderBalanceAfter: Number(data.sender_balance_after),
    idempotentReplay: Boolean(data.idempotent_replay),
    riskWarnings: data.risk_warnings || [],
    securityChecks: data.security_checks || {},
    timestamp: new Date(),
  };
}

export async function revokeConsent(userId) {
  const resp = await fetch(`${API_BASE}/api/v1/consent/revoke`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ user_id: userId }),
  });
  return parseResponse(resp);
}
