/**
 * WalletSecurityScreen
 *
 * Lets the user:
 *   - Switch active Payer wallet
 *   - Verify PIN to unlock payer session
 *   - Inspect balance, transaction ledger, and security/risk audit log
 *   - Revoke biometric consent (GDPR right-to-erasure)
 */
import { useCallback, useEffect, useState } from 'react';
import {
  formatCurrency,
  formatTimestamp,
  getWalletSummary,
  revokeConsent,
  verifyPayerPin,
} from '../services/api';

export default function WalletSecurityScreen({
  wallets,
  activePayerId,
  unlockedPayerIds,
  onSelectPayer,
  onPayerUnlocked,
  onDataChanged,
}) {
  const [summary, setSummary] = useState(null);
  const [loading, setLoading] = useState(false);
  const [pinInput, setPinInput] = useState('');
  const [pinMsg, setPinMsg] = useState(null);
  const [pinError, setPinError] = useState(null);
  const [revoking, setRevoking] = useState(false);
  const [confirmRevoke, setConfirmRevoke] = useState(false);

  const loadSummary = useCallback(async () => {
    if (!activePayerId) {
      setSummary(null);
      return;
    }
    setLoading(true);
    try {
      const data = await getWalletSummary(activePayerId);
      setSummary(data);
    } catch {
      setSummary(null);
    } finally {
      setLoading(false);
    }
  }, [activePayerId]);

  useEffect(() => {
    loadSummary();
    setPinMsg(null);
    setPinError(null);
    setConfirmRevoke(false);
  }, [loadSummary]);

  const handleVerifyPin = async (e) => {
    e.preventDefault();
    if (!activePayerId) return;
    setPinError(null);
    setPinMsg(null);
    try {
      const res = await verifyPayerPin({ userId: activePayerId, authPin: pinInput });
      setPinInput('');
      setPinMsg(`Session unlocked for ${res.display_name}.`);
      onPayerUnlocked(activePayerId);
    } catch (err) {
      setPinError(err.message || 'PIN verification failed.');
    }
  };

  const handleRevoke = async () => {
    if (!activePayerId) return;
    setRevoking(true);
    try {
      await revokeConsent(activePayerId);
      setConfirmRevoke(false);
      await onDataChanged();
      await loadSummary();
    } catch (err) {
      setPinError(err.message || 'Consent revocation failed.');
    } finally {
      setRevoking(false);
    }
  };

  const isUnlocked = activePayerId && unlockedPayerIds.includes(activePayerId);

  return (
    <div className="space-y-5 animate-fade-in">
      {/* Active Payer Switcher */}
      <div className="rounded-3xl border border-white/10 bg-gray-900/80 p-5 space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="text-base font-bold text-white">Active Payer Wallet</h2>
          {activePayerId && (
            <span
              className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold border ${
                isUnlocked
                  ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30'
                  : 'bg-amber-500/15 text-amber-300 border-amber-500/30'
              }`}
            >
              {isUnlocked ? 'PIN Verified Session' : 'Session Locked'}
            </span>
          )}
        </div>

        {wallets.length === 0 ? (
          <p className="text-xs text-gray-400">
            No wallets found. Enroll at least one user in the "Enroll Face" tab.
          </p>
        ) : (
          <div className="space-y-2">
            {wallets.map((w) => {
              const selected = w.user_id === activePayerId;
              return (
                <button
                  key={w.user_id}
                  type="button"
                  onClick={() => onSelectPayer(w.user_id)}
                  className={`w-full flex items-center justify-between rounded-2xl border px-4 py-3 text-left transition ${
                    selected
                      ? 'border-brand-500 bg-brand-600/15'
                      : 'border-white/10 bg-white/[0.03] hover:bg-white/[0.06]'
                  }`}
                >
                  <div>
                    <p className="text-sm font-semibold text-white">{w.display_name}</p>
                    <p className="font-mono text-[11px] text-gray-400">
                      {w.masked_id} · {w.wallet_status}
                      {!w.consent_active ? ' · consent revoked' : ''}
                    </p>
                  </div>
                  <div className="text-right">
                    <p className="text-sm font-bold text-emerald-400">
                      {formatCurrency(w.demo_balance)}
                    </p>
                    {selected && (
                      <span className="text-[10px] font-semibold uppercase text-brand-300">
                        Active Sender
                      </span>
                    )}
                  </div>
                </button>
              );
            })}
          </div>
        )}

        {/* Quick PIN Unlock */}
        {activePayerId && summary && summary.wallet_status === 'active' && (
          <form onSubmit={handleVerifyPin} className="pt-2 border-t border-white/10 space-y-2">
            <label className="block text-[11px] font-semibold uppercase tracking-wider text-gray-400">
              Verify Payer PIN (with 5-attempt brute-force guard)
            </label>
            <div className="flex gap-2">
              <input
                type="password"
                inputMode="numeric"
                maxLength={8}
                placeholder="Enter PIN (default 1234)"
                value={pinInput}
                onChange={(e) => setPinInput(e.target.value.replace(/\D/g, '').slice(0, 8))}
                className="flex-1 rounded-xl border border-white/15 bg-white/5 px-3 py-2 font-mono text-sm text-white placeholder:font-sans placeholder:text-xs placeholder-gray-500 outline-none focus:border-brand-500"
              />
              <button
                type="submit"
                className="rounded-xl bg-brand-600 px-4 py-2 text-xs font-semibold text-white hover:bg-brand-500 transition"
              >
                Verify
              </button>
            </div>
            {pinMsg && <p className="text-xs text-emerald-400">{pinMsg}</p>}
            {pinError && <p className="text-xs text-red-400">{pinError}</p>}
          </form>
        )}
      </div>

      {/* Ledger & Audit Log */}
      {loading && <p className="text-center text-xs text-gray-400">Loading ledger…</p>}

      {summary && (
        <>
          <div className="rounded-3xl border border-white/10 bg-gray-900/80 p-5 space-y-3">
            <h3 className="text-sm font-bold text-white">Recent Transactions</h3>
            {summary.transactions.length === 0 ? (
              <p className="text-xs text-gray-500">No transactions yet for this wallet.</p>
            ) : (
              <div className="space-y-2 max-h-56 overflow-y-auto pr-1">
                {summary.transactions.map((t) => (
                  <div
                    key={t.txn_id}
                    className="flex items-center justify-between rounded-xl border border-white/10 bg-white/[0.02] px-3.5 py-2.5 text-xs"
                  >
                    <div>
                      <p className="font-semibold text-gray-200">
                        {t.direction === 'sent' ? 'Sent to ' : 'Received from '}
                        {t.counterparty_name}
                      </p>
                      <p className="text-[11px] text-gray-500">
                        {t.counterparty_masked_id} · {formatTimestamp(t.created_at)}
                      </p>
                    </div>
                    <span
                      className={`font-bold ${
                        t.direction === 'sent' ? 'text-rose-400' : 'text-emerald-400'
                      }`}
                    >
                      {t.direction === 'sent' ? '-' : '+'}
                      {formatCurrency(t.amount)}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="rounded-3xl border border-white/10 bg-gray-900/80 p-5 space-y-3">
            <h3 className="text-sm font-bold text-white">Security & Risk Audit Trail</h3>
            {summary.audit_events.length === 0 ? (
              <p className="text-xs text-gray-500">No audit events recorded.</p>
            ) : (
              <div className="space-y-2 max-h-52 overflow-y-auto pr-1">
                {summary.audit_events.map((ev) => (
                  <div
                    key={ev.event_id}
                    className="rounded-xl border border-white/10 bg-white/[0.02] px-3.5 py-2 text-xs"
                  >
                    <div className="flex items-center justify-between">
                      <span className="font-mono font-semibold text-gray-200">
                        {ev.event_type}
                      </span>
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                          ev.outcome === 'success'
                            ? 'bg-emerald-500/15 text-emerald-300'
                            : ev.outcome === 'blocked' || ev.outcome === 'locked'
                              ? 'bg-red-500/15 text-red-300'
                              : 'bg-amber-500/15 text-amber-300'
                        }`}
                      >
                        {ev.outcome}
                      </span>
                    </div>
                    <p className="mt-0.5 text-[11px] text-gray-500">
                      {formatTimestamp(ev.created_at)}
                    </p>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* GDPR Consent Revocation */}
          {summary.consent_active && (
            <div className="rounded-3xl border border-red-500/25 bg-red-500/5 p-5 space-y-3">
              <h3 className="text-sm font-bold text-red-200">GDPR Biometric Erasure</h3>
              <p className="text-xs text-red-200/75 leading-relaxed">
                Revoking consent permanently deletes {summary.display_name}&apos;s encrypted facial template and closes their wallet while preserving financial audit records.
              </p>
              {!confirmRevoke ? (
                <button
                  type="button"
                  onClick={() => setConfirmRevoke(true)}
                  className="rounded-xl border border-red-500/40 bg-red-500/15 px-4 py-2 text-xs font-semibold text-red-200 hover:bg-red-500/25 transition"
                >
                  Revoke Biometric Consent
                </button>
              ) : (
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    disabled={revoking}
                    onClick={handleRevoke}
                    className="rounded-xl bg-red-600 px-4 py-2 text-xs font-semibold text-white hover:bg-red-500 disabled:opacity-40"
                  >
                    {revoking ? 'Erasing…' : 'Confirm Permanent Erasure'}
                  </button>
                  <button
                    type="button"
                    onClick={() => setConfirmRevoke(false)}
                    className="rounded-xl border border-white/15 px-3 py-2 text-xs text-gray-300 hover:bg-white/10"
                  >
                    Cancel
                  </button>
                </div>
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}
