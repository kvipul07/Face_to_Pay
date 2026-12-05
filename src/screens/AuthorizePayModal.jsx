/**
 * AuthorizePayModal
 *
 * Step 3: Enter amount & numeric security PIN to authorize atomic transfer.
 * Sends sender_id, receiver_id, amount, auth_pin, idempotency_key, and the
 * single-use HMAC scan_token from /api/v1/biometrics/identify.
 */
import { useCallback, useMemo, useState } from 'react';
import { v4 as uuidv4 } from 'uuid';
import { authorizePayment, formatCurrency, maskAccountId } from '../services/api';

const QUICK_AMOUNTS = ['10', '25', '50', '100'];

export default function AuthorizePayModal({
  payer,
  candidate,
  onSuccess,
  onCancel,
  onRescanNeeded,
}) {
  const [amount, setAmount] = useState('');
  const [pin, setPin] = useState('');
  const [showPin, setShowPin] = useState(false);
  const [processing, setProcessing] = useState(false);
  const [error, setError] = useState(null);
  const [errorCode, setErrorCode] = useState(null);
  // Stable idempotency key per form input so double-clicks cannot double-charge
  const [idempotencyKey, setIdempotencyKey] = useState(() => uuidv4());

  const payerBalance = Number(payer?.demo_balance || 0);
  const numericAmount = Number(amount || 0);

  const balanceWarning = useMemo(() => {
    if (!numericAmount || numericAmount <= 0) return null;
    if (numericAmount > payerBalance) {
      return `Exceeds available balance (${formatCurrency(payerBalance)}).`;
    }
    if (payerBalance > 0 && numericAmount / payerBalance > 0.8) {
      return 'Exceeds 80% of wallet balance — Risk Engine will log a high-amount advisory flag.';
    }
    return null;
  }, [numericAmount, payerBalance]);

  const handleAmountChange = (val) => {
    setAmount(val);
    setIdempotencyKey(uuidv4());
    setError(null);
    setErrorCode(null);
  };

  const handlePinChange = (e) => {
    const digits = e.target.value.replace(/\D/g, '').slice(0, 8);
    setPin(digits);
  };

  const handleSubmit = useCallback(
    async (e) => {
      e.preventDefault();
      setError(null);
      setErrorCode(null);

      if (!payer?.user_id) {
        setError('Please select an active sender wallet before paying.');
        return;
      }
      if (!amount || Number(amount) <= 0) {
        setError('Enter an amount greater than 0.');
        return;
      }
      if (Number(amount) > payerBalance) {
        setError(`Insufficient balance. Available: ${formatCurrency(payerBalance)}.`);
        return;
      }
      if (!/^\d{4,8}$/.test(pin)) {
        setError('Enter your 4 to 8 digit numeric security PIN.');
        return;
      }

      try {
        setProcessing(true);
        const result = await authorizePayment({
          senderId: payer.user_id,
          receiverId: candidate.userId || candidate.id,
          amount,
          pin,
          idempotencyKey,
          scanToken: candidate.scanToken,
        });

        onSuccess({
          ...result,
          senderLabel: `${payer.display_name} (${payer.masked_id})`,
          recipientLabel: `${candidate.displayName} (${candidate.maskedId || maskAccountId(candidate.id)})`,
        });
      } catch (err) {
        setError(err.message || 'Payment authorization failed.');
        setErrorCode(err.reasonCode || null);
        // Clear PIN on authentication failure so user re-enters intentionally
        if (err.reasonCode === 'INVALID_PIN' || err.reasonCode === 'PIN_LOCKED') {
          setPin('');
        }
        // Generate a fresh key if blocked by risk or invalid token so next retry is clean
        if (err.reasonCode === 'RISK_BLOCKED' || err.reasonCode === 'INVALID_SCAN_TOKEN') {
          setIdempotencyKey(uuidv4());
        }
        setProcessing(false);
      }
    },
    [amount, pin, payer, payerBalance, candidate, idempotencyKey, onSuccess],
  );

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm animate-fade-in">
      <div className="relative w-full max-w-md rounded-3xl border border-white/10 bg-gray-900 shadow-2xl animate-slide-up overflow-hidden">
        {processing && (
          <div className="absolute inset-0 z-10 flex flex-col items-center justify-center gap-4 bg-gray-950/95 backdrop-blur">
            <Spinner />
            <div className="text-center">
              <p className="text-sm font-semibold text-white">Authorizing Secure Transfer…</p>
              <p className="mt-1 text-xs text-gray-400">
                Verifying PIN · Scan Token · Risk Rules · Atomic Lock
              </p>
            </div>
          </div>
        )}

        {/* Header */}
        <div className="border-b border-white/10 px-6 pt-5 pb-4">
          <div className="flex items-center justify-between">
            <h3 className="text-lg font-bold text-white">Authorize & Pay</h3>
            <span className="rounded-full bg-emerald-500/15 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-300 border border-emerald-500/30">
              Token Protected
            </span>
          </div>
          <div className="mt-2 flex items-center justify-between text-xs text-gray-400">
            <span>
              To <strong className="text-white">{candidate.displayName}</strong>{' '}
              <span className="font-mono text-gray-500">
                ({candidate.maskedId || maskAccountId(candidate.id)})
              </span>
            </span>
            <span>
              Balance: <strong className="text-emerald-400">{formatCurrency(payerBalance)}</strong>
            </span>
          </div>
        </div>

        <form onSubmit={handleSubmit} className="p-6 space-y-5">
          {/* Amount */}
          <div>
            <label
              htmlFor="pay-amount"
              className="block text-xs font-semibold uppercase tracking-wider text-gray-400 mb-2"
            >
              Amount (USD Credits)
            </label>
            <div className="relative">
              <span className="absolute left-4 top-1/2 -translate-y-1/2 text-lg font-bold text-gray-400">
                $
              </span>
              <input
                id="pay-amount"
                type="number"
                inputMode="decimal"
                step="0.01"
                min="0.01"
                placeholder="0.00"
                autoFocus
                value={amount}
                onChange={(e) => handleAmountChange(e.target.value)}
                className="w-full rounded-2xl border border-white/15 bg-white/5 py-3 pl-9 pr-4 text-2xl font-bold text-white placeholder-gray-600 outline-none transition focus:border-brand-500 focus:ring-2 focus:ring-brand-500/30"
              />
            </div>

            <div className="mt-2.5 flex gap-2">
              {QUICK_AMOUNTS.map((preset) => (
                <button
                  key={preset}
                  type="button"
                  onClick={() => handleAmountChange(preset)}
                  className="flex-1 rounded-xl border border-white/10 bg-white/5 py-1.5 text-xs font-semibold text-gray-300 hover:bg-white/10 hover:text-white transition"
                >
                  ${preset}
                </button>
              ))}
            </div>

            {balanceWarning && (
              <p
                className={`mt-2 text-xs ${
                  numericAmount > payerBalance ? 'text-red-400' : 'text-amber-300'
                }`}
              >
                {balanceWarning}
              </p>
            )}
          </div>

          {/* PIN */}
          <div>
            <div className="flex items-center justify-between mb-2">
              <label
                htmlFor="pay-pin"
                className="text-xs font-semibold uppercase tracking-wider text-gray-400"
              >
                Security PIN (4–8 digits)
              </label>
              <button
                type="button"
                onClick={() => setShowPin((s) => !s)}
                className="text-xs text-brand-400 hover:text-brand-300"
              >
                {showPin ? 'Hide' : 'Show'}
              </button>
            </div>
            <input
              id="pay-pin"
              type={showPin ? 'text' : 'password'}
              inputMode="numeric"
              autoComplete="off"
              maxLength={8}
              placeholder="Enter PIN (default: 1234)"
              value={pin}
              onChange={handlePinChange}
              className="w-full rounded-2xl border border-white/15 bg-white/5 px-4 py-3 text-center font-mono text-xl tracking-[0.4em] font-bold text-white placeholder:text-xs placeholder:tracking-normal placeholder:font-sans placeholder-gray-500 outline-none transition focus:border-brand-500 focus:ring-2 focus:ring-brand-500/30"
            />
            <div className="mt-2.5 flex justify-center gap-2">
              {[0, 1, 2, 3].map((i) => (
                <span key={i} className={`pin-dot ${pin.length > i ? 'filled' : ''}`} />
              ))}
            </div>
          </div>

          {/* Error banner */}
          {error && (
            <div className="rounded-2xl bg-red-500/10 px-4 py-3 text-xs text-red-300 ring-1 ring-inset ring-red-500/25 space-y-2">
              <p className="font-semibold text-red-200">
                {errorCode === 'RISK_BLOCKED'
                  ? 'Blocked by Fraud & Risk Engine'
                  : errorCode === 'PIN_LOCKED'
                    ? 'Security Lockout Active'
                    : errorCode === 'INVALID_SCAN_TOKEN'
                      ? 'Scan Token Expired or Used'
                      : 'Authorization Failed'}
              </p>
              <p>{error}</p>
              {errorCode === 'INVALID_SCAN_TOKEN' && (
                <button
                  type="button"
                  onClick={onRescanNeeded}
                  className="rounded-lg bg-red-500/20 px-3 py-1.5 text-xs font-semibold text-red-100 hover:bg-red-500/30"
                >
                  Re-scan Face Now
                </button>
              )}
            </div>
          )}

          {/* Actions */}
          <div className="flex flex-col gap-2.5 pt-1">
            <button
              type="submit"
              disabled={processing}
              className="w-full rounded-2xl bg-brand-600 py-3.5 text-base font-semibold text-white shadow-lg shadow-brand-600/30 transition-all hover:bg-brand-500 active:scale-[0.98] disabled:opacity-40"
            >
              {processing
                ? 'Authorizing…'
                : `Pay ${numericAmount > 0 ? formatCurrency(numericAmount) : '$0.00'}`}
            </button>
            <button
              type="button"
              onClick={onCancel}
              disabled={processing}
              className="w-full rounded-2xl border border-white/10 bg-white/5 py-3 text-sm font-semibold text-gray-300 transition-all hover:bg-white/10 disabled:opacity-30"
            >
              Back
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

function Spinner() {
  return (
    <svg className="h-10 w-10 animate-spin text-brand-400" fill="none" viewBox="0 0 24 24">
      <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="3" />
      <path
        className="opacity-75"
        fill="currentColor"
        d="M4 12a8 8 0 018-8v3a5 5 0 00-5 5H4z"
      />
    </svg>
  );
}
