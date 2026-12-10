/**
 * Face-to-Pay · Real Backend API Client (JWT Single-Session Auth)
 */

const API_BASE = import.meta.env.VITE_API_BASE || '';
const TOKEN_STORAGE_KEY = 'f2p_access_token';

export class ApiError extends Error {
  constructor(message, { status = 500, reasonCode = null } = {}) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.reasonCode = reasonCode;
  }
}

export function getStoredToken() {
  try {
    return localStorage.getItem(TOKEN_STORAGE_KEY);
  } catch {
    return null;
  }
}

export function setStoredToken(token) {
  try {
    if (token) localStorage.setItem(TOKEN_STORAGE_KEY, token);
  } catch {
    // ignore storage quota errors
  }
}

export function clearStoredToken() {
  try {
    localStorage.removeItem(TOKEN_STORAGE_KEY);
  } catch {
    // ignore
  }
}

function authHeaders(extra = {}) {
  const token = getStoredToken();
  const headers = { ...extra };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  return headers;
}

async function parseResponse(resp) {
  let payload = null;
  try {
    payload = await resp.json();
  } catch {
    payload = null;
  }

  if (!resp.ok) {
    if (resp.status === 401) {
      clearStoredToken();
    }
    let detail =
      payload?.detail ||
      payload?.title ||
      `Request failed with status ${resp.status}`;
    if (Array.isArray(detail)) {
      detail = detail.map((d) => d?.msg || JSON.stringify(d)).join('; ');
    }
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

export function formatFacetopayHandle(displayName, maskedId) {
  const cleanName = String(displayName || '')
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]/g, '');
  if (cleanName.length >= 2) {
    return `${cleanName.slice(0, 3)}***@facetopay`;
  }
  const cleanId = String(maskedId || '').replace(/[^a-zA-Z0-9]/g, '');
  return `${(cleanId || 'usr').slice(0, 4).toLowerCase()}***@facetopay`;
}

export function formatCurrency(amount) {
  const num = Number(amount || 0);
  return new Intl.NumberFormat('en-IN', {
    style: 'currency',
    currency: 'INR',
    minimumFractionDigits: num % 1 === 0 ? 0 : 2,
    maximumFractionDigits: 2,
  }).format(num);
}

export function formatTimestamp(value) {
  const date = value instanceof Date ? value : new Date(value);
  return new Intl.DateTimeFormat('en-IN', {
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(date);
}

/* ── Auth calls ──────────────────────────────────────────────── */

export async function registerUser({
  fullName,
  email,
  phoneNumber,
  password,
  pin,
  consentGiven,
  imageBlob,
}) {
  const form = new FormData();
  form.append('full_name', fullName.trim());
  form.append('email', email.trim());
  form.append('phone_number', phoneNumber.trim());
  form.append('password', password);
  form.append('pin', pin);
  form.append('consent_given', consentGiven ? 'true' : 'false');
  form.append('image', imageBlob, 'enroll-face.jpg');

  const resp = await fetch(`${API_BASE}/api/v1/auth/register`, {
    method: 'POST',
    body: form,
  });
  const data = await parseResponse(resp);
  if (data?.access_token) {
    setStoredToken(data.access_token);
  }
  return data;
}

export async function loginUser({ identifier, password }) {
  const resp = await fetch(`${API_BASE}/api/v1/auth/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ identifier: identifier.trim(), password }),
  });
  const data = await parseResponse(resp);
  if (data?.access_token) {
    setStoredToken(data.access_token);
  }
  return data;
}

export async function logoutUser() {
  const token = getStoredToken();
  try {
    if (token) {
      await fetch(`${API_BASE}/api/v1/auth/logout`, {
        method: 'POST',
        headers: authHeaders(),
      });
    }
  } finally {
    clearStoredToken();
  }
}

export async function getMe() {
  const resp = await fetch(`${API_BASE}/api/v1/auth/me`, {
    headers: authHeaders(),
  });
  return parseResponse(resp);
}

export async function verifyPayerPin({ authPin }) {
  const resp = await fetch(`${API_BASE}/api/v1/auth/verify-pin`, {
    method: 'POST',
    headers: authHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({ auth_pin: authPin }),
  });
  return parseResponse(resp);
}

/* ── Wallet & Funding calls ──────────────────────────────────── */

export async function getMyWalletSummary() {
  const resp = await fetch(`${API_BASE}/api/v1/wallets/me/summary`, {
    headers: authHeaders(),
  });
  return parseResponse(resp);
}

export async function addFundingMethod(payload) {
  const resp = await fetch(`${API_BASE}/api/v1/wallet/funding-methods`, {
    method: 'POST',
    headers: authHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload),
  });
  return parseResponse(resp);
}

export async function deleteFundingMethod(methodId) {
  const resp = await fetch(
    `${API_BASE}/api/v1/wallet/funding-methods/${encodeURIComponent(methodId)}`,
    {
      method: 'DELETE',
      headers: authHeaders(),
    },
  );
  return parseResponse(resp);
}

export async function addFunds(payload) {
  const resp = await fetch(`${API_BASE}/api/v1/wallet/add-funds`, {
    method: 'POST',
    headers: authHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(payload),
  });
  return parseResponse(resp);
}

/* ── Biometrics & Transfer calls ─────────────────────────────── */

export async function identifyFace(imageBlob) {
  const form = new FormData();
  form.append('image', imageBlob, 'scan-frame.jpg');

  const resp = await fetch(`${API_BASE}/api/v1/biometrics/identify`, {
    method: 'POST',
    headers: authHeaders(),
    body: form,
  });
  const data = await parseResponse(resp);
  return {
    id: data.user_id,
    userId: data.user_id,
    displayName: data.display_name,
    maskedId: data.masked_id,
    handle: data.handle,
    confidence: data.confidence,
    livenessVerified: data.liveness_verified ?? true,
    scanToken: data.scan_token,
  };
}

export async function authorizePayment({
  receiverId,
  amount,
  pin,
  idempotencyKey,
  scanToken,
}) {
  const resp = await fetch(`${API_BASE}/api/v1/wallet/transfer`, {
    method: 'POST',
    headers: authHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({
      receiver_id: receiverId,
      amount: Number(amount).toFixed(2),
      auth_pin: pin,
      idempotency_key: idempotencyKey,
      scan_token: scanToken,
    }),
  });
  const data = await parseResponse(resp);
  return {
    success: true,
    transactionRef: data.txn_ref,
    amount: Number(data.amount),
    senderBalanceAfter: Number(data.sender_balance_after),
    idempotentReplay: Boolean(data.idempotent_replay),
    riskWarnings: data.risk_warnings || [],
    securityChecks: data.security_checks || {},
    timestamp: new Date(),
  };
}

export async function revokeConsent() {
  const resp = await fetch(`${API_BASE}/api/v1/consent/revoke`, {
    method: 'POST',
    headers: authHeaders(),
  });
  return parseResponse(resp);
}
