/**
 * ProfileScreen ("You" tab)
 *
 * Strictly single-session:
 *   - Displays ONLY the currently signed-in user's details (no account switcher)
 *   - Linked funding methods + Add Money / Link Account action
 *   - Explicit Sign Out button
 */
import Avatar from '../components/Avatar';
import { formatCurrency } from '../services/api';

export default function ProfileScreen({
  currentUser,
  fundingMethods = [],
  onOpenAddMoney,
  onOpenMoney,
  onOpenPrivacy,
  onSignOut,
}) {
  return (
    <div className="flex flex-col flex-1 animate-fade-in">
      <header className="sticky top-0 z-20 bg-dark-background px-page-margin pt-gutter-lg pb-gutter-md flex items-center justify-between">
        <h1 className="font-headline text-headline-lg-mobile text-dark-on-surface">You</h1>
        <span className="font-label text-label-md text-dark-on-surface-variant">
          Single-Session Auth
        </span>
      </header>

      <main className="flex-1 px-page-margin pb-28 flex flex-col gap-section">
        {/* Signed-In User Card */}
        <section className="rounded-xl bg-dark-surface-container border border-dark-outline-variant p-gutter-xl flex flex-col gap-gutter-lg">
          <div className="flex items-center gap-gutter-lg">
            <Avatar
              name={currentUser?.full_name || 'FP'}
              size="md"
              showDot={Boolean(currentUser?.consent_active)}
              borderClass="border-2 border-ice-blue"
            />
            <div className="min-w-0 flex-1">
              <h2 className="font-headline text-headline-lg-mobile text-dark-on-surface truncate">
                {currentUser?.full_name}
              </h2>
              <p className="font-mono text-mono-md text-dark-on-surface-variant truncate">
                {currentUser?.handle}
              </p>
              <div className="mt-gutter-xs inline-flex items-center gap-1.5 rounded-full bg-success-container text-on-success-container px-gutter-md py-1 font-label text-label-sm">
                <span
                  className="material-symbols-outlined text-[14px]"
                  style={{ fontVariationSettings: "'FILL' 1" }}
                  aria-hidden="true"
                >
                  verified_user
                </span>
                {currentUser?.consent_active ? 'Opted-In • Universal Registry' : 'Consent Revoked'}
              </div>
            </div>
          </div>

          <div className="rounded-lg bg-dark-surface-container-high border border-dark-outline-variant p-gutter-md space-y-gutter-sm">
            <DetailItem icon="mail" label="Email" value={currentUser?.email || '—'} />
            <DetailItem icon="call" label="Phone" value={currentUser?.phone_number || '—'} />
            <DetailItem
              icon="account_balance_wallet"
              label="Wallet Balance"
              value={formatCurrency(currentUser?.demo_balance || 0)}
            />
          </div>
        </section>

        {/* Linked Funding Methods Summary */}
        <section className="rounded-xl bg-dark-surface-container border border-dark-outline-variant p-gutter-xl flex flex-col gap-gutter-md">
          <div className="flex items-center justify-between">
            <h3 className="font-title text-title-md text-dark-on-surface">
              Linked Payment Methods
            </h3>
            <button
              type="button"
              onClick={onOpenAddMoney}
              className="font-label text-label-md text-ice-blue hover:underline"
            >
              + Add / Link
            </button>
          </div>

          {fundingMethods.length === 0 ? (
            <p className="font-body text-body-md text-dark-on-surface-variant">
              No funding accounts linked yet. Link UPI, Card, or Net Banking to top up your wallet.
            </p>
          ) : (
            <div className="flex flex-col gap-gutter-xs">
              {fundingMethods.map((m) => (
                <div
                  key={m.method_id}
                  className="rounded-md bg-dark-surface-container-high border border-dark-outline-variant px-gutter-md py-2.5 flex items-center justify-between"
                >
                  <div className="flex items-center gap-gutter-sm min-w-0">
                    <span className="material-symbols-outlined text-ice-blue text-title-md">
                      {m.method_type === 'upi'
                        ? 'qr_code_2'
                        : m.method_type === 'card'
                          ? 'credit_card'
                          : 'account_balance'}
                    </span>
                    <span className="font-label text-label-md text-dark-on-surface truncate">
                      {m.label}
                    </span>
                  </div>
                  <span className="font-label text-label-sm text-dark-on-surface-variant uppercase">
                    {m.method_type}
                  </span>
                </div>
              ))}
            </div>
          )}

          <button
            type="button"
            onClick={onOpenAddMoney}
            className="w-full inline-flex items-center justify-center gap-gutter-sm rounded-full bg-ice-blue text-on-ice-blue py-3 font-label text-label-lg hover:opacity-90"
          >
            <span className="material-symbols-outlined text-title-md">add_card</span>
            <span>Add Money / Link Account</span>
          </button>
        </section>

        {/* Shortcuts */}
        <section className="rounded-xl bg-dark-surface-container border border-dark-outline-variant divide-y divide-dark-outline-variant">
          <ActionRow
            icon="receipt_long"
            title="Wallet & Transaction Ledger"
            subtitle="View your funding top-ups and face-to-pay transfers"
            onClick={onOpenMoney}
          />
          <ActionRow
            icon="shield"
            title="Biometric Consent & Audit Log"
            subtitle="Inspect security checks or erase facial template"
            onClick={onOpenPrivacy}
          />
        </section>

        {/* Explicit Sign Out */}
        <button
          type="button"
          onClick={onSignOut}
          className="w-full inline-flex items-center justify-center gap-gutter-sm rounded-full border border-dark-error/50 bg-dark-surface-container py-3.5 font-label text-label-lg text-dark-error hover:bg-dark-on-error/40 transition-colors duration-state-change"
        >
          <span className="material-symbols-outlined text-title-lg" aria-hidden="true">
            logout
          </span>
          <span>Sign Out</span>
        </button>
      </main>
    </div>
  );
}

function DetailItem({ icon, label, value }) {
  return (
    <div className="flex items-center justify-between gap-gutter-md">
      <div className="flex items-center gap-gutter-sm text-dark-on-surface-variant">
        <span className="material-symbols-outlined text-title-md" aria-hidden="true">
          {icon}
        </span>
        <span className="font-label text-label-md">{label}</span>
      </div>
      <span className="font-label text-label-md text-dark-on-surface truncate tabular-nums">
        {value}
      </span>
    </div>
  );
}

function ActionRow({ icon, title, subtitle, onClick }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="w-full px-gutter-lg py-gutter-lg flex items-center gap-gutter-md text-left hover:bg-dark-surface-container-high transition-colors duration-state-change first:rounded-t-xl last:rounded-b-xl"
    >
      <div className="w-10 h-10 rounded-full bg-dark-surface-container-high text-ice-blue flex items-center justify-center shrink-0">
        <span className="material-symbols-outlined text-title-lg" aria-hidden="true">
          {icon}
        </span>
      </div>
      <div className="flex-1 min-w-0">
        <p className="font-title text-title-md text-dark-on-surface">{title}</p>
        <p className="font-body text-body-md text-dark-on-surface-variant truncate">{subtitle}</p>
      </div>
      <span className="material-symbols-outlined text-dark-on-surface-variant" aria-hidden="true">
        chevron_right
      </span>
    </button>
  );
}
