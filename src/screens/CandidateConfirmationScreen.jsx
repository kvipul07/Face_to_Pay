/**
 * CandidateConfirmationScreen
 *
 * Strict confirmation gate between face identification and payment authorization.
 * Displays the matched recipient, masked ID, confidence score, liveness badge,
 * and signed scan token status — zero payment inputs appear here.
 */
import { maskAccountId } from '../services/api';

function confidenceLabel(score) {
  if (score >= 0.85) {
    return {
      text: 'High Confidence',
      color: 'bg-emerald-500/20 text-emerald-300 ring-emerald-500/35',
    };
  }
  if (score >= 0.72) {
    return {
      text: 'Verified Match',
      color: 'bg-brand-500/20 text-brand-300 ring-brand-500/35',
    };
  }
  return {
    text: 'Threshold Match',
    color: 'bg-amber-500/20 text-amber-300 ring-amber-500/35',
  };
}

function initials(name) {
  return (name || '?')
    .split(' ')
    .filter(Boolean)
    .map((w) => w[0])
    .join('')
    .toUpperCase()
    .slice(0, 2);
}

export default function CandidateConfirmationScreen({ candidate, onConfirm, onReject }) {
  const conf = confidenceLabel(candidate.confidence);
  const masked = candidate.maskedId || maskAccountId(candidate.id);
  const pct = Math.round(candidate.confidence * 100);

  return (
    <div className="flex flex-col items-center justify-center py-4 animate-fade-in">
      <p className="mb-4 text-center text-xs font-semibold uppercase tracking-widest text-gray-400">
        Step 2 · Confirm Recipient
      </p>

      <div className="w-full animate-slide-up rounded-3xl border border-white/10 bg-gray-900/90 p-7 shadow-2xl backdrop-blur">
        {/* Avatar */}
        <div className="mx-auto mb-4 flex h-20 w-20 items-center justify-center rounded-full bg-brand-600/20 ring-2 ring-brand-500/50">
          <span className="text-2xl font-bold text-brand-300">
            {initials(candidate.displayName)}
          </span>
        </div>

        {/* Name */}
        <h2 className="text-center text-2xl font-bold text-white">
          {candidate.displayName}
        </h2>

        {/* Masked ID */}
        <p className="mt-1 text-center font-mono text-xs text-gray-400">
          Wallet ID: {masked}
        </p>

        {/* Security badges */}
        <div className="mt-5 flex flex-wrap justify-center gap-2">
          <span
            className={`inline-flex items-center gap-1.5 rounded-full px-3.5 py-1 text-xs font-semibold ring-1 ring-inset ${conf.color}`}
          >
            <MatchIcon />
            {conf.text} · {pct}%
          </span>

          {candidate.livenessVerified && (
            <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-3 py-1 text-xs font-semibold text-emerald-300 ring-1 ring-inset ring-emerald-500/30">
              Live Face OK
            </span>
          )}

          {candidate.scanToken && (
            <span className="inline-flex items-center gap-1 rounded-full bg-sky-500/15 px-3 py-1 text-xs font-semibold text-sky-300 ring-1 ring-inset ring-sky-500/30">
              Scan Token Bound
            </span>
          )}
        </div>

        <div className="my-6 h-px bg-white/10" />

        <div className="flex flex-col gap-3">
          <button
            type="button"
            onClick={onConfirm}
            className="w-full rounded-2xl bg-brand-600 py-3.5 text-base font-semibold text-white shadow-lg shadow-brand-600/30 transition-all hover:bg-brand-500 active:scale-[0.98]"
          >
            Confirm & Enter Amount
          </button>
          <button
            type="button"
            onClick={onReject}
            className="w-full rounded-2xl border border-white/10 bg-white/5 py-3 text-sm font-semibold text-gray-300 transition-all hover:bg-white/10 active:scale-[0.98]"
          >
            Cancel · Re-scan Face
          </button>
        </div>
      </div>

      <p className="mt-5 max-w-sm text-center text-xs leading-relaxed text-gray-500">
        Confirming only verifies who you are paying. No funds move until you enter the
        amount and authorize with your PIN.
      </p>
    </div>
  );
}

function MatchIcon() {
  return (
    <svg className="h-3.5 w-3.5" viewBox="0 0 20 20" fill="currentColor">
      <path
        fillRule="evenodd"
        d="M10 1l3.09 1.636A12.044 12.044 0 0118 5.07v4.363c0 4.02-2.558 7.582-6.346 9.14L10 19.5l-1.654-.927C4.558 17.015 2 13.453 2 9.433V5.07a12.044 12.044 0 014.91-2.434L10 1zm3.707 7.293a1 1 0 00-1.414 0L9 11.586l-1.293-1.293a1 1 0 10-1.414 1.414l2 2a1 1 0 001.414 0l4-4a1 1 0 000-1.414z"
        clipRule="evenodd"
      />
    </svg>
  );
}
