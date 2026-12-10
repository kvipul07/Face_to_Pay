/**
 * MoneyScreen
 *
 * Strictly scoped to the signed-in user:
 *   - Individual wallet balance & Add Money / Link Account action
 *   - Linked funding methods (UPI, Card, Net Banking)
 *   - 4-digit PIN verification guard
 *   - Signed-in user's own transaction ledger (top-ups & P2P transfers)
 */
import { useState } from 'react';
import Avatar from '../components/Avatar';
import {
  deleteFundingMethod,
  formatCurrency,
  formatTimestamp,
  verifyPayerPin,
} from '../services/api';

export default function MoneyScreen({
  currentUser,
  fundingMethods = [],
  summary,
  loadingSummary,
  pinUnlocked,
  onPinUnlocked,
  onOpenAddMoney,
  onDataChanged,
}) {
  const [pinInput, setPinInput] = useState('');
  const [pinMsg, setPinMsg] = useState(null);
  const [pinError, setPinError] = useState(null);
  const [verifyingPin, setVerifyingPin] = useState(false);
  const [deletingId, setDeletingId] = useState(null);

  const handleVerifyPin = async (e) => {
    e.preventDefault();
    setPinError(null);
    setPinMsg(null);
    try {
      setVerifyingPin(true);
      const res = await verifyPayerPin({ authPin: pinInput });
      setPinInput('');
      setPinMsg(`PIN verified for ${res.display_name}`);
      onPinUnlocked();
    } catch (err) {
      setPinError(err.message || 'PIN verification failed.');
    } finally {
      setVerifyingPin(false);
    }
  };

  const handleDeleteMethod = async (methodId) => {
    setDeletingId(methodId);
    try {
      await deleteFundingMethod(methodId);
      await onDataChanged();
    } finally {
      setDeletingId(null);
    }
  };

  return (
    <div className="flex flex-col flex-1 animate-fade-in">
      <header className="sticky top-0 z-20 bg-dark-background px-page-margin pt-gutter-lg pb-gutter-md flex items-center justify-between">
        <h1 className="font-headline text-headline-lg-mobile text-dark-on-surface">Money</h1>
        <span
          className={`inline-flex items-center gap-1.5 rounded-full px-gutter-md py-1 font-label text-label-sm ${
            pinUnlocked
              ? 'bg-success-container text-on-success-container'
              : 'bg-dark-surface-container-high text-dark-on-surface-variant border border-dark-outline-variant'
          }`}
        >
          <span className="material-symbols-outlined text-[14px]" aria-hidden="true">
            {pinUnlocked ? 'lock_open' : 'lock'}
          </span>
          {pinUnlocked ? 'PIN Verified' : 'PIN Guarded'}
        </span>
      </header>

      <main className="flex-1 px-page-margin pb-28 flex flex-col gap-section">
        {/* Individual Wallet Balance Card */}
        <section className="rounded-xl bg-dark-surface-container border border-dark-outline-variant p-gutter-xl flex flex-col gap-gutter-md">
          <div className="flex items-center justify-between gap-gutter-md">
            <div className="flex items-center gap-gutter-md min-w-0">
              <Avatar
                name={currentUser?.full_name || 'FP'}
                size="sm"
                showDot={Boolean(currentUser?.consent_active)}
              />
              <div className="min-w-0">
                <p className="font-title text-title-md text-dark-on-surface truncate">
                  {currentUser?.full_name}
                </p>
                <p className="font-mono text-mono-md text-dark-on-surface-variant truncate">
                  {currentUser?.handle}
                </p>
              </div>
            </div>

            <button
              type="button"
              onClick={onOpenAddMoney}
              className="shrink-0 inline-flex items-center gap-1 rounded-full bg-google-blue text-on-google-blue px-gutter-lg py-2 font-label text-label-lg hover:opacity-90"
            >
              <span className="material-symbols-outlined text-title-md">add</span>
              <span>Add Money</span>
            </button>
          </div>

          <div className="pt-gutter-xs">
            <p className="font-label text-label-md text-dark-on-surface-variant">
              Available Wallet Balance
            </p>
            <p className="font-display text-display-lg-mobile text-dark-on-surface tabular-nums mt-0.5">
              {formatCurrency(currentUser?.demo_balance || 0)}
            </p>
          </div>

          {currentUser?.wallet_status === 'active' && (
            <form
              onSubmit={handleVerifyPin}
              className="pt-gutter-md border-t border-dark-outline-variant flex flex-col gap-gutter-sm"
            >
              <label
                htmlFor="money-pin-verify"
                className="font-label text-label-md text-dark-on-surface-variant"
              >
                Verify Your 4-Digit Payment PIN
              </label>
              <div className="flex gap-gutter-sm">
                <input
                  id="money-pin-verify"
                  type="password"
                  inputMode="numeric"
                  maxLength={4}
                  placeholder="4-digit PIN"
                  value={pinInput}
                  onChange={(e) => {
                    setPinInput(e.target.value.replace(/\D/g, '').slice(0, 4));
                    setPinError(null);
                    setPinMsg(null);
                  }}
                  className="flex-1 rounded-full bg-dark-surface-container-high border border-dark-outline-variant px-gutter-lg py-2 font-mono text-body-md text-dark-on-surface placeholder:font-body placeholder:text-dark-outline focus:border-ice-blue focus:outline-none"
                />
                <button
                  type="submit"
                  disabled={verifyingPin || pinInput.length !== 4}
                  className="rounded-full bg-ice-blue text-on-ice-blue px-gutter-xl py-2 font-label text-label-lg hover:opacity-90 disabled:opacity-40 transition-opacity duration-state-change"
                >
                  {verifyingPin ? '…' : 'Verify'}
                </button>
              </div>
              {pinMsg && <p className="font-label text-label-md text-success">{pinMsg}</p>}
              {pinError && <p className="font-label text-label-md text-dark-error">{pinError}</p>}
            </form>
          )}
        </section>

        {/* Linked Funding Methods */}
        <section className="flex flex-col gap-gutter-md">
          <div className="flex items-center justify-between">
            <h2 className="font-title text-title-lg text-dark-on-surface">
              Linked Funding Sources
            </h2>
            <button
              type="button"
              onClick={onOpenAddMoney}
              className="font-label text-label-md text-ice-blue hover:underline"
            >
              + Link / Add
            </button>
          </div>

          {fundingMethods.length === 0 ? (
            <div className="rounded-xl bg-dark-surface-container border border-dark-outline-variant p-gutter-lg flex items-center justify-between gap-gutter-md">
              <p className="font-body text-body-md text-dark-on-surface-variant">
                Link a UPI ID, Card, or Bank Account to add money to your wallet.
              </p>
              <button
                type="button"
                onClick={onOpenAddMoney}
                className="shrink-0 rounded-full bg-ice-blue text-on-ice-blue px-gutter-lg py-2 font-label text-label-md"
              >
                Link
              </button>
            </div>
          ) : (
            <div className="rounded-xl bg-dark-surface-container border border-dark-outline-variant divide-y divide-dark-outline-variant">
              {fundingMethods.map((m) => (
                <div
                  key={m.method_id}
                  className="px-gutter-lg py-gutter-md flex items-center justify-between gap-gutter-md"
                >
                  <div className="flex items-center gap-gutter-md min-w-0">
                    <div className="w-10 h-10 rounded-full bg-dark-surface-container-high text-ice-blue flex items-center justify-center shrink-0">
                      <span className="material-symbols-outlined text-title-lg">
                        {m.method_type === 'upi'
                          ? 'qr_code_2'
                          : m.method_type === 'card'
                            ? 'credit_card'
                            : 'account_balance'}
                      </span>
                    </div>
                    <div className="min-w-0">
                      <p className="font-title text-title-md text-dark-on-surface truncate">
                        {m.label}
                      </p>
                      <p className="font-label text-label-sm text-dark-on-surface-variant uppercase">
                        {m.method_type} · {m.masked_identifier}
                      </p>
                    </div>
                  </div>
                  <button
                    type="button"
                    disabled={deletingId === m.method_id}
                    onClick={() => handleDeleteMethod(m.method_id)}
                    aria-label={`Remove ${m.label}`}
                    className="w-8 h-8 rounded-full text-dark-on-surface-variant hover:text-dark-error hover:bg-dark-surface-container-high flex items-center justify-center"
                  >
                    <span className="material-symbols-outlined text-title-md">delete</span>
                  </button>
                </div>
              ))}
            </div>
          )}
        </section>

        {/* Transactions Ledger */}
        <section className="flex flex-col gap-gutter-md">
          <h2 className="font-title text-title-lg text-dark-on-surface">Transactions</h2>
          {loadingSummary ? (
            <p className="font-body text-body-md text-dark-on-surface-variant">
              Loading ledger…
            </p>
          ) : !summary || summary.transactions.length === 0 ? (
            <div className="rounded-xl bg-dark-surface-container border border-dark-outline-variant p-gutter-lg">
              <p className="font-body text-body-md text-dark-on-surface-variant">
                No transactions yet. Add money or scan a recipient&apos;s face to pay.
              </p>
            </div>
          ) : (
            <div className="rounded-xl bg-dark-surface-container border border-dark-outline-variant divide-y divide-dark-outline-variant">
              {summary.transactions.map((t) => {
                const isCredit = t.direction === 'credit' || t.direction === 'received';
                return (
                  <div
                    key={t.txn_id}
                    className="px-gutter-lg py-gutter-md flex items-center justify-between gap-gutter-md"
                  >
                    <div className="flex items-center gap-gutter-md min-w-0">
                      <div
                        className={`w-10 h-10 rounded-full flex items-center justify-center shrink-0 ${
                          isCredit
                            ? 'bg-success-container text-on-success-container'
                            : 'bg-dark-surface-container-high text-dark-on-surface'
                        }`}
                      >
                        <span className="material-symbols-outlined text-title-lg" aria-hidden="true">
                          {t.direction === 'credit'
                            ? 'add'
                            : t.direction === 'received'
                              ? 'south_west'
                              : 'north_east'}
                        </span>
                      </div>
                      <div className="min-w-0">
                        <p className="font-title text-title-md text-dark-on-surface truncate">
                          {t.direction === 'credit'
                            ? t.counterparty_name
                            : t.direction === 'sent'
                              ? `Paid ${t.counterparty_name}`
                              : `Received from ${t.counterparty_name}`}
                        </p>
                        <p className="font-label text-label-md text-dark-on-surface-variant truncate">
                          <span className="font-mono text-dark-on-surface">{t.txn_ref}</span> ·{' '}
                          {t.counterparty_masked_id} · {formatTimestamp(t.created_at)}
                        </p>
                      </div>
                    </div>
                    <span
                      className={`font-title text-title-md tabular-nums shrink-0 ${
                        isCredit ? 'text-success' : 'text-dark-on-surface'
                      }`}
                    >
                      {isCredit ? '+' : '-'}
                      {formatCurrency(t.amount)}
                    </span>
                  </div>
                );
              })}
            </div>
          )}
        </section>
      </main>
    </div>
  );
}
