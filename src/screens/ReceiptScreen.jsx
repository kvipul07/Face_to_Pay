/**
 * ReceiptScreen
 *
 * Stitch-styled payment confirmation displaying transaction ID,
 * updated wallet balance, security verification summary, and risk advisories.
 */
import { formatCurrency, formatTimestamp } from '../services/api';

export default function ReceiptScreen({ receipt, onDone }) {
  const checks = receipt.securityChecks || {};

  return (
    <div className="min-h-screen w-full max-w-md mx-auto bg-dark-background flex flex-col justify-between animate-fade-in">
      {/* Top Bar */}
      <header className="px-page-margin pt-gutter-lg pb-gutter-md flex items-center justify-between">
        <div className="w-10 h-10" aria-hidden="true" />
        <h1 className="font-title text-title-md text-dark-on-surface">Payment Receipt</h1>
        <div className="w-10 h-10" aria-hidden="true" />
      </header>

      {/* Main Content */}
      <main className="flex-1 px-page-margin py-gutter-md flex flex-col items-center justify-center gap-section">
        <div className="flex flex-col items-center text-center gap-gutter-md">
          <div className="relative">
            <div className="flex h-20 w-20 items-center justify-center rounded-full bg-success-container text-success border border-success/40">
              <span
                className="material-symbols-outlined text-[42px]"
                style={{ fontVariationSettings: "'FILL' 1" }}
                aria-hidden="true"
              >
                check_circle
              </span>
            </div>
            <div className="absolute inset-[-6px] animate-pulse-ring rounded-full border border-success/30 pointer-events-none" />
          </div>

          <div className="flex flex-col items-center gap-gutter-xs">
            <span className="font-label text-label-md text-success">Payment Successful</span>
            <p className="font-display text-display-lg text-dark-on-surface tabular-nums">
              {formatCurrency(receipt.amount)}
            </p>
          </div>
        </div>

        {/* Details Card */}
        <article className="w-full rounded-xl bg-dark-surface-container border border-dark-outline-variant p-gutter-xl space-y-gutter-lg animate-slide-up">
          <DetailRow label="From" value={receipt.senderLabel} />
          <DetailRow label="To" value={receipt.recipientLabel} />
          <DetailRow
            label="Remaining Wallet Balance"
            value={formatCurrency(receipt.senderBalanceAfter)}
            highlight
          />

          <div className="h-px bg-dark-outline-variant" />

          <DetailRow label="Transaction ID" value={receipt.transactionRef} mono />
          <DetailRow label="Date & Time" value={formatTimestamp(receipt.timestamp)} />

          {/* Security Verification Summary */}
          <div className="pt-gutter-xs">
            <p className="font-label text-label-md text-dark-on-surface-variant mb-gutter-sm">
              Security Checks Passed
            </p>
            <div className="flex flex-wrap gap-1.5">
              {checks.pin_verified && <Badge text="Bcrypt PIN" />}
              {checks.scan_token_verified && <Badge text="Signed Scan Token" />}
              {checks.risk_checked && <Badge text="Risk Engine Passed" />}
              {checks.atomic_row_lock && <Badge text="Atomic DB Lock" />}
            </div>
          </div>

          {receipt.riskWarnings?.length > 0 && (
            <div className="rounded-md border border-warning/40 bg-on-warning/40 p-gutter-md text-label-md text-warning">
              <p className="font-semibold">Risk Advisory Logged:</p>
              <ul className="mt-1 list-disc list-inside space-y-0.5 opacity-90">
                {receipt.riskWarnings.map((w, idx) => (
                  <li key={idx}>{w}</li>
                ))}
              </ul>
            </div>
          )}
        </article>
      </main>

      {/* Bottom CTA */}
      <footer className="px-page-margin pb-section pt-gutter-lg">
        <button
          type="button"
          onClick={onDone}
          className="w-full inline-flex items-center justify-center gap-gutter-sm rounded-full bg-google-blue text-on-google-blue px-6 py-4 text-label-lg font-label transition-opacity duration-state-change hover:opacity-90 active:scale-[0.98] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ice-blue"
        >
          <span>Done</span>
        </button>
      </footer>
    </div>
  );
}

function DetailRow({ label, value, mono, highlight }) {
  return (
    <div className="flex flex-col gap-0.5">
      <span className="font-label text-label-md text-dark-on-surface-variant">{label}</span>
      <span
        className={`break-all ${
          highlight
            ? 'font-title text-title-md text-success tabular-nums'
            : mono
              ? 'font-mono text-mono-md text-dark-on-surface-variant'
              : 'font-body text-body-md text-dark-on-surface'
        }`}
      >
        {value}
      </span>
    </div>
  );
}

function Badge({ text }) {
  return (
    <span className="inline-flex items-center gap-1 rounded-full bg-success-container text-on-success-container px-gutter-md py-1 font-label text-label-sm">
      <span
        className="material-symbols-outlined text-[13px]"
        style={{ fontVariationSettings: "'FILL' 1" }}
        aria-hidden="true"
      >
        verified_user
      </span>
      {text}
    </span>
  );
}
