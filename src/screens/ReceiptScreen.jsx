/**
 * ReceiptScreen
 *
 * Final confirmation displaying transaction ID, updated wallet balance,
 * security verification summary, and any advisory risk flags.
 */
import { formatCurrency, formatTimestamp } from '../services/api';

export default function ReceiptScreen({ receipt, onDone }) {
  const checks = receipt.securityChecks || {};

  return (
    <div className="flex flex-col items-center justify-center py-4 animate-fade-in">
      <div className="relative mb-5">
        <div className="flex h-20 w-20 items-center justify-center rounded-full bg-emerald-500/20 ring-2 ring-emerald-400/40">
          <svg className="h-10 w-10 text-emerald-400" viewBox="0 0 52 52">
            <circle
              className="stroke-emerald-400/30"
              cx="26"
              cy="26"
              r="24"
              fill="none"
              strokeWidth="3"
            />
            <path
              className="animate-check-draw"
              fill="none"
              stroke="currentColor"
              strokeWidth="4"
              strokeLinecap="round"
              strokeLinejoin="round"
              strokeDasharray="100"
              strokeDashoffset="100"
              d="M14 27l7.8 7.8L38 17"
            />
          </svg>
        </div>
        <div className="absolute inset-[-6px] animate-pulse-ring rounded-full border-2 border-emerald-400/30" />
      </div>

      <h2 className="text-xl font-bold text-white">Payment Successful</h2>
      <p className="mt-1 text-4xl font-extrabold text-emerald-400">
        {formatCurrency(receipt.amount)}
      </p>

      {/* Details Card */}
      <div className="mt-6 w-full animate-slide-up rounded-3xl border border-white/10 bg-gray-900/85 p-6 space-y-3.5 shadow-xl">
        <DetailRow label="From" value={receipt.senderLabel} />
        <DetailRow label="To" value={receipt.recipientLabel} />
        <DetailRow
          label="Remaining Wallet Balance"
          value={formatCurrency(receipt.senderBalanceAfter)}
          highlight
        />
        <div className="h-px bg-white/10" />
        <DetailRow label="Transaction ID" value={receipt.transactionRef} mono />
        <DetailRow label="Date & Time" value={formatTimestamp(receipt.timestamp)} />

        {/* Security Verification Summary */}
        <div className="pt-2">
          <p className="text-[11px] font-semibold uppercase tracking-wider text-gray-500 mb-2">
            Security Checks Passed
          </p>
          <div className="flex flex-wrap gap-1.5">
            {checks.pin_verified && <Badge text="Bcrypt PIN" />}
            {checks.scan_token_verified && <Badge text="Signed Scan Token" />}
            {checks.risk_checked && <Badge text="Risk Engine Passed" />}
            {checks.atomic_row_lock && <Badge text="Atomic DB Lock" />}
          </div>
        </div>

        {/* Advisory warnings */}
        {receipt.riskWarnings?.length > 0 && (
          <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-3 text-xs text-amber-200">
            <p className="font-semibold">Risk Advisory Logged:</p>
            <ul className="mt-1 list-disc list-inside space-y-0.5 text-amber-200/85">
              {receipt.riskWarnings.map((w, idx) => (
                <li key={idx}>{w}</li>
              ))}
            </ul>
          </div>
        )}
      </div>

      <button
        type="button"
        onClick={onDone}
        className="mt-6 w-full rounded-2xl bg-brand-600 py-3.5 text-base font-semibold text-white shadow-lg shadow-brand-600/25 transition-all hover:bg-brand-500 active:scale-[0.98]"
      >
        Done · Scan Another Face
      </button>
    </div>
  );
}

function DetailRow({ label, value, mono, highlight }) {
  return (
    <div className="flex flex-col gap-0.5">
      <span className="text-[11px] font-semibold uppercase tracking-wider text-gray-500">
        {label}
      </span>
      <span
        className={`break-all ${
          highlight
            ? 'text-base font-bold text-emerald-400'
            : mono
              ? 'font-mono text-xs text-gray-400'
              : 'text-sm text-gray-200'
        }`}
      >
        {value}
      </span>
    </div>
  );
}

function Badge({ text }) {
  return (
    <span className="rounded-full bg-emerald-500/15 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-300 border border-emerald-500/25">
      {text}
    </span>
  );
}
