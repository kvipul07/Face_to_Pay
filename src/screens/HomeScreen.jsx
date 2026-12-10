import { useState } from 'react';
import Avatar from '../components/Avatar';
import { formatCurrency } from '../services/api';

export default function HomeScreen({
  currentUser,
  onScanFace,
  onAddMoney,
  onOpenMoney,
  onOpenPrivacy,
  onOpenYou,
}) {
  const [revealBalance, setRevealBalance] = useState(true);

  return (
    <div className="flex flex-col flex-1 animate-fade-in">
      {/* Top Bar & Signed-In User Avatar */}
      <header className="sticky top-0 z-20 bg-dark-background px-page-margin pt-gutter-lg pb-gutter-md flex items-center justify-between gap-gutter-md">
        <div className="flex items-center gap-gutter-sm min-w-0">
          <div className="w-10 h-10 rounded-full bg-dark-surface-container border border-dark-outline-variant flex items-center justify-center shrink-0">
            <span className="material-symbols-outlined text-ice-blue text-title-lg" aria-hidden="true">
              face
            </span>
          </div>
          <div className="min-w-0">
            <p className="font-title text-title-md text-dark-on-surface truncate">
              Face-to-Pay
            </p>
            <p className="font-label text-label-sm text-dark-on-surface-variant truncate">
              Signed in as {currentUser?.full_name}
            </p>
          </div>
        </div>

        <button
          type="button"
          onClick={onOpenYou}
          aria-label={`${currentUser?.full_name || 'Profile'} — ${
            currentUser?.consent_active ? 'Opted-In' : 'Consent Revoked'
          }`}
          title="Account & Profile"
          className="relative rounded-full focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ice-blue"
        >
          <Avatar
            name={currentUser?.full_name || 'FP'}
            size="sm"
            showDot={Boolean(currentUser?.consent_active)}
          />
        </button>
      </header>

      {/* Main Scrollable Content */}
      <main className="flex-1 px-page-margin pt-gutter-xs pb-36 flex flex-col gap-section">
        {/* Dark Slate Hero Banner */}
        <section
          aria-label="Face-to-Pay wallet overview"
          className="rounded-xl bg-dark-surface-container border border-dark-outline-variant p-gutter-xl flex items-center justify-between gap-gutter-md"
        >
          <div className="flex-1 flex flex-col items-start gap-gutter-sm">
            <span className="inline-flex items-center gap-1 rounded-full bg-success-container text-on-success-container px-2.5 py-0.5 font-label text-label-sm">
              <span
                className="material-symbols-outlined text-[13px]"
                style={{ fontVariationSettings: "'FILL' 1" }}
                aria-hidden="true"
              >
                verified_user
              </span>
              Universal Discovery Active
            </span>
            <h1 className="font-headline text-headline-lg-mobile text-dark-on-surface text-balance">
              Pay by Face, Safely
            </h1>
            <p className="font-body text-body-md text-dark-on-surface-variant text-pretty">
              Wallet Balance:{' '}
              <strong className="text-dark-on-surface tabular-nums">
                {formatCurrency(currentUser?.demo_balance || 0)}
              </strong>
            </p>
            <div className="pt-gutter-xs flex flex-wrap gap-gutter-sm">
              <button
                type="button"
                onClick={onAddMoney}
                className="inline-flex items-center justify-center gap-1.5 rounded-full bg-ice-blue text-on-ice-blue px-gutter-lg py-2 text-label-lg font-label transition-opacity duration-state-change hover:opacity-90"
              >
                <span className="material-symbols-outlined text-title-md" aria-hidden="true">
                  add
                </span>
                <span>Add Money</span>
              </button>
            </div>
          </div>

          {/* Geometric Vector Art */}
          <div className="shrink-0 w-24 h-24 flex items-center justify-center" aria-hidden="true">
            <svg viewBox="0 0 96 96" className="w-full h-full" fill="none" xmlns="http://www.w3.org/2000/svg">
              <rect x="8" y="8" width="80" height="80" rx="20" fill="#282A2C" />
              <circle cx="48" cy="48" r="28" stroke="#0B57D0" strokeWidth="2.5" strokeDasharray="6 4" />
              <ellipse cx="48" cy="46" rx="15" ry="19" stroke="#A8C7FA" strokeWidth="2.5" />
              <circle cx="42" cy="42" r="2.2" fill="#A8C7FA" />
              <circle cx="54" cy="42" r="2.2" fill="#A8C7FA" />
              <path d="M42 52C44 54.5 52 54.5 54 52" stroke="#6DD58C" strokeWidth="2.2" strokeLinecap="round" />
              <path d="M24 30V22H32" stroke="#A8C7FA" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
              <path d="M72 30V22H64" stroke="#A8C7FA" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
              <path d="M24 66V74H32" stroke="#A8C7FA" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
              <path d="M72 66V74H64" stroke="#A8C7FA" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          </div>
        </section>

        {/* 4-Column Quick Action Grid */}
        <section aria-label="Quick actions" className="grid grid-cols-4 gap-gutter-md">
          <QuickActionTile
            icon="center_focus_strong"
            label="Scan to pay"
            onClick={onScanFace}
          />
          <QuickActionTile
            icon="add_card"
            label="Add money"
            onClick={onAddMoney}
          />
          <QuickActionTile
            icon="account_balance_wallet"
            label="My wallet"
            onClick={onOpenMoney}
          />
          <QuickActionTile
            icon="verified_user"
            label="Audit & risk"
            onClick={onOpenPrivacy}
          />
        </section>

        {/* Two Side-by-Side Outlined Dark Pill Cards */}
        <section aria-label="Wallet shortcuts" className="grid grid-cols-2 gap-gutter-md items-stretch">
          <button
            type="button"
            onClick={() => setRevealBalance((prev) => !prev)}
            className="h-full flex items-center gap-gutter-sm rounded-full bg-dark-surface-container border border-dark-outline-variant px-gutter-lg py-gutter-md text-left transition-colors duration-state-change hover:bg-dark-surface-container-high"
          >
            <span className="material-symbols-outlined text-dark-primary text-title-lg shrink-0" aria-hidden="true">
              account_balance
            </span>
            <div className="flex flex-col min-w-0">
              <span className="font-label text-label-md text-dark-on-surface truncate">
                Wallet balance
              </span>
              <span className="font-label text-label-md text-dark-primary tabular-nums truncate">
                {revealBalance ? formatCurrency(currentUser?.demo_balance || 0) : 'Check'}
              </span>
            </div>
          </button>

          <button
            type="button"
            onClick={onOpenMoney}
            className="h-full flex items-center gap-gutter-sm rounded-full bg-dark-surface-container border border-dark-outline-variant px-gutter-lg py-gutter-md text-left transition-colors duration-state-change hover:bg-dark-surface-container-high"
          >
            <span className="material-symbols-outlined text-dark-primary text-title-lg shrink-0" aria-hidden="true">
              receipt_long
            </span>
            <div className="flex flex-col min-w-0">
              <span className="font-label text-label-md text-dark-on-surface truncate">
                Transactions
              </span>
              <span className="font-label text-label-md text-dark-primary truncate">
                See all
              </span>
            </div>
          </button>
        </section>

        {/* Mandatory Live Face Verification Card */}
        <section
          aria-label="Live face capture payment requirement"
          className="rounded-xl bg-dark-surface-container border border-dark-outline-variant p-gutter-xl flex flex-col gap-gutter-md"
        >
          <div className="flex items-start gap-gutter-md">
            <div className="w-11 h-11 rounded-full bg-dark-secondary-container text-dark-on-secondary-container flex items-center justify-center shrink-0">
              <span className="material-symbols-outlined text-headline-lg-mobile" aria-hidden="true">
                photo_camera
              </span>
            </div>
            <div className="flex-1 min-w-0">
              <h2 className="font-title text-title-md text-dark-on-surface">
                Live Camera Verification Required
              </h2>
              <p className="font-body text-body-md text-dark-on-surface-variant mt-1">
                To prevent unauthorized transfers, capture a live photo of the recipient right at payment time. Our liveness &amp; anti-spoof engine discovers matching consented users securely.
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={onScanFace}
            className="w-full inline-flex items-center justify-center gap-gutter-sm rounded-full bg-dark-surface-container-high border border-dark-outline-variant py-3 font-label text-label-lg text-ice-blue hover:bg-dark-surface-container-highest transition-colors duration-state-change"
          >
            <span className="material-symbols-outlined text-title-lg" aria-hidden="true">
              center_focus_strong
            </span>
            <span>Open Live Face Scanner</span>
          </button>
        </section>
      </main>
    </div>
  );
}

function QuickActionTile({ icon, label, onClick }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="flex flex-col items-center gap-gutter-sm group focus-visible:outline-none"
    >
      <div className="w-14 h-14 rounded-md bg-google-blue text-on-google-blue flex items-center justify-center transition-opacity duration-state-change group-hover:opacity-90">
        <span className="material-symbols-outlined text-headline-lg-mobile" aria-hidden="true">
          {icon}
        </span>
      </div>
      <span className="font-label text-label-md text-dark-on-surface text-center leading-tight">
        {label}
      </span>
    </button>
  );
}
