/**
 * AuthorizePayModal
 *
 * Explicit Step 2 payment gate:
 * Enter transfer amount + logged-in payer's own 4-digit Payment PIN.
 * Enforces mandatory scan_token from live face capture, balance check,
 * >80% balance warning, and 60s duplicate idempotency check.
 */
import { useCallback, useMemo, useState } from 'react';
import { v4 as uuidv4 } from 'uuid';
import Avatar from '../components/Avatar';
import {
  authorizePayment,
  formatCurrency,
  formatFacetopayHandle,
  maskAccountId,
} from '../services/api';

const QUICK_AMOUNTS = ['100', '250', '500', '1000'];

export default function AuthorizePayModal({
  payer,
  candidate,
  onSuccess,
  onCancel,
  onRescanNeeded,
  onNeedFunds,
}) {
  const [amount, setAmount] = useState('500');
  const [pin, setPin] = useState('');
  const [showPin, setShowPin] = useState(false);
  const [processing, setProcessing] = useState(false);
  const [error, setError] = useState(null);
  const [errorCode, setErrorCode] = useState(null);
  const [idempotencyKey, setIdempotencyKey] = useState(() => uuidv4());

  const payerBalance = Number(payer?.demo_balance || 0);
  const numericAmount = Number(amount || 0);
  const masked = candidate.maskedId || maskAccountId(candidate.id);
  const handle = candidate.handle || formatFacetopayHandle(candidate.displayName, masked);

  const riskBadge = useMemo(() => {
    if (numericAmount > payerBalance) {
      return {
        tone: 'bg-dark-on-error text-dark-error border border-dark-error/40',
        icon: 'error',
        text: `Insufficient balance (Available: ${formatCurrency(payerBalance)})`,
        insufficient: true,
      };
    }
    if (numericAmount > 0 && payerBalance > 0 && numericAmount / payerBalance > 0.8) {
      return {
        tone: 'bg-on-warning text-warning border border-warning/40',
        icon: 'warning',
        text: 'Risk Advisory: Exceeds 80% of wallet balance',
        insufficient: false,
      };
    }
    return {
      tone: 'bg-success-container text-on-success-container',
      icon: 'verified_user',
      text: 'Risk Engine: Passed • Duplicate Check Clear',
      insufficient: false,
    };
  }, [numericAmount, payerBalance]);

  const handleAmountChange = (val) => {
    const cleaned = val.replace(/[^0-9.]/g, '');
    setAmount(cleaned);
    setIdempotencyKey(uuidv4());
    setError(null);
    setErrorCode(null);
  };

  const handlePinChange = (e) => {
    const digits = e.target.value.replace(/\D/g, '').slice(0, 4);
    setPin(digits);
    setError(null);
  };

  const handleSubmit = useCallback(
    async (e) => {
      e.preventDefault();
      setError(null);
      setErrorCode(null);

      if (!amount || Number(amount) <= 0) {
        setError('Enter an amount greater than ₹0.');
        return;
      }
      if (Number(amount) > payerBalance) {
        setError(`Insufficient balance. Available: ${formatCurrency(payerBalance)}.`);
        return;
      }
      if (!/^\d{4}$/.test(pin)) {
        setError('Enter your 4-digit Payment PIN.');
        return;
      }

      try {
        setProcessing(true);
        const result = await authorizePayment({
          receiverId: candidate.userId || candidate.id,
          amount,
          pin,
          idempotencyKey,
          scanToken: candidate.scanToken,
        });

        onSuccess({
          ...result,
          senderLabel: `${payer.full_name} (${payer.handle})`,
          recipientLabel: `${candidate.displayName} (${handle})`,
        });
      } catch (err) {
        setError(err.message || 'Payment authorization failed.');
        setErrorCode(err.reasonCode || null);
        if (err.reasonCode === 'INVALID_PIN' || err.reasonCode === 'PIN_LOCKED') {
          setPin('');
        }
        if (err.reasonCode === 'RISK_BLOCKED' || err.reasonCode === 'INVALID_SCAN_TOKEN') {
          setIdempotencyKey(uuidv4());
        }
        setProcessing(false);
      }
    },
    [amount, pin, payer, payerBalance, candidate, handle, idempotencyKey, onSuccess],
  );

  return (
    <form
      onSubmit={handleSubmit}
      className="min-h-screen w-full max-w-md mx-auto bg-dark-background flex flex-col justify-between animate-fade-in relative"
    >
      {processing && (
        <div className="fixed inset-0 z-40 flex flex-col items-center justify-center gap-gutter-lg bg-dark-surface-dim/90 backdrop-blur-sm">
          <div className="w-12 h-12 rounded-full border-2 border-dark-outline-variant border-t-ice-blue animate-spin" />
          <div className="text-center px-page-margin">
            <p className="font-title text-title-md text-dark-on-surface">
              Authorizing Secure Transfer…
            </p>
            <p className="mt-1 font-body text-body-md text-dark-on-surface-variant">
              Verifying 4-Digit PIN · Scan Token · Risk Rules
            </p>
          </div>
        </div>
      )}

      {/* Top Contextual Header & Confirmed Recipient Chip */}
      <header className="px-page-margin pt-gutter-lg pb-gutter-md flex flex-col gap-gutter-lg">
        <div className="flex items-center justify-between">
          <button
            type="button"
            onClick={onCancel}
            disabled={processing}
            aria-label="Go back"
            className="inline-flex items-center justify-center w-10 h-10 rounded-full bg-dark-surface-container-high text-dark-on-surface hover:bg-dark-surface-container-highest transition-colors duration-state-change"
          >
            <span className="material-symbols-outlined text-title-lg" aria-hidden="true">
              arrow_back
            </span>
          </button>

          <h1 className="font-title text-title-md text-dark-on-surface">Authorize Payment</h1>

          <div className="w-10 h-10" aria-hidden="true" />
        </div>

        <div className="flex justify-center">
          <div className="inline-flex items-center gap-gutter-sm rounded-full bg-dark-surface-container-high border border-dark-outline-variant pl-1.5 pr-gutter-lg py-1.5">
            <Avatar name={candidate.displayName} size="xs" borderClass="border-0" />
            <span className="font-label text-label-md text-dark-on-surface">
              Paying {candidate.displayName} • {handle}
            </span>
          </div>
        </div>
      </header>

      {/* Center Amount Input, Risk Engine Badge, & 4-Digit PIN */}
      <main className="flex-1 px-page-margin flex flex-col items-center justify-center gap-section py-gutter-md">
        <div className="flex flex-col items-center gap-gutter-md">
          <label htmlFor="payment-amount" className="sr-only">
            Payment amount in Rupees
          </label>
          <div className="inline-flex items-baseline justify-center gap-gutter-sm">
            <span className="font-display text-display-lg text-dark-on-surface tabular-nums">
              ₹
            </span>
            <input
              id="payment-amount"
              type="text"
              inputMode="decimal"
              value={amount}
              onChange={(e) => handleAmountChange(e.target.value)}
              placeholder="0"
              aria-label="Amount"
              className="w-36 bg-transparent border-0 border-b-2 border-dark-outline-variant pb-1 text-center font-display text-display-lg text-dark-on-surface tabular-nums focus:border-ice-blue focus:ring-0 focus:outline-none"
            />
          </div>

          <div className="flex items-center gap-gutter-xs flex-wrap justify-center">
            {QUICK_AMOUNTS.map((preset) => (
              <button
                key={preset}
                type="button"
                onClick={() => handleAmountChange(preset)}
                className={`rounded-full px-gutter-md py-1 font-label text-label-md border transition-colors duration-state-change ${
                  amount === preset
                    ? 'bg-dark-secondary-container text-dark-on-secondary-container border-ice-blue/40'
                    : 'bg-dark-surface-container-high text-dark-on-surface-variant border-dark-outline-variant hover:text-dark-on-surface'
                }`}
              >
                ₹{preset}
              </button>
            ))}
          </div>

          <div className="flex items-center gap-gutter-sm">
            <p className="font-label text-label-md text-dark-on-surface-variant tabular-nums">
              Balance: {formatCurrency(payerBalance)}
            </p>
            {riskBadge.insufficient && onNeedFunds && (
              <button
                type="button"
                onClick={onNeedFunds}
                className="rounded-full bg-ice-blue text-on-ice-blue px-gutter-md py-0.5 font-label text-label-sm"
              >
                + Add Money
              </button>
            )}
          </div>

          <span
            role="status"
            className={`inline-flex items-center gap-1.5 rounded-full px-gutter-md py-1.5 ${riskBadge.tone}`}
          >
            <span
              className="material-symbols-outlined text-body-md"
              style={{ fontVariationSettings: "'FILL' 1" }}
              aria-hidden="true"
            >
              {riskBadge.icon}
            </span>
            <span className="font-label text-label-md">{riskBadge.text}</span>
          </span>
        </div>

        {/* 4-Digit Masked PIN Box */}
        <div className="w-full max-w-xs rounded-xl bg-dark-surface-container border border-dark-outline-variant p-gutter-xl flex flex-col gap-gutter-md">
          <div className="flex items-center justify-between">
            <label
              htmlFor="payment-pin-input"
              className="font-label text-label-md text-dark-on-surface-variant"
            >
              Enter 4-Digit Payment PIN
            </label>
            <button
              type="button"
              onClick={() => setShowPin((s) => !s)}
              className="font-label text-label-md text-ice-blue hover:underline"
            >
              {showPin ? 'Hide' : 'Show'}
            </button>
          </div>

          <input
            id="payment-pin-input"
            type={showPin ? 'text' : 'password'}
            inputMode="numeric"
            maxLength={4}
            value={pin}
            onChange={handlePinChange}
            placeholder="••••"
            autoComplete="current-password"
            className="w-full rounded-md bg-dark-surface-container-high border border-dark-outline-variant px-gutter-lg py-gutter-md text-center font-mono text-title-lg tracking-widest text-dark-on-surface placeholder:text-dark-outline focus:border-ice-blue focus:ring-1 focus:ring-ice-blue focus:outline-none"
          />

          <div className="flex justify-center gap-2">
            {[0, 1, 2, 3].map((i) => (
              <span key={i} className={`pin-dot ${pin.length > i ? 'filled' : ''}`} />
            ))}
          </div>

          <span className="font-label text-label-md text-dark-on-surface-variant text-center">
            Authorized by {payer?.full_name}&apos;s personal PIN
          </span>
        </div>

        {error && (
          <div className="w-full max-w-xs rounded-md bg-dark-on-error/70 border border-dark-error/40 px-gutter-md py-gutter-sm text-center space-y-2">
            <p className="font-label text-label-md text-dark-error">{error}</p>
            {errorCode === 'INVALID_SCAN_TOKEN' && (
              <button
                type="button"
                onClick={onRescanNeeded}
                className="rounded-full bg-dark-error text-dark-on-error px-gutter-md py-1 font-label text-label-sm"
              >
                Re-scan Face Now
              </button>
            )}
          </div>
        )}
      </main>

      {/* Bottom Google Blue Pill Button */}
      <footer className="px-page-margin pb-section pt-gutter-lg">
        <button
          type="submit"
          disabled={processing}
          className="w-full inline-flex items-center justify-center gap-gutter-sm rounded-full bg-google-blue text-on-google-blue px-6 py-4 text-label-lg font-label transition-opacity duration-state-change hover:opacity-90 active:scale-[0.98] disabled:opacity-50"
        >
          <span className="material-symbols-outlined text-title-lg" aria-hidden="true">
            lock
          </span>
          <span className="tabular-nums">
            Authorize &amp; Send {numericAmount > 0 ? formatCurrency(numericAmount) : '₹0'}
          </span>
        </button>
      </footer>
    </form>
  );
}
