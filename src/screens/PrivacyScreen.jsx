/**
 * PrivacyScreen
 *
 * Strictly scoped to the signed-in user:
 *   - Biometric protection & consent status ("Safe")
 *   - Signed-in user's own Security & Risk Audit Trail
 *   - GDPR Biometric Erasure (Revoke Consent -> signs user out)
 */
import { useState } from 'react';
import { formatTimestamp, revokeConsent } from '../services/api';

export default function PrivacyScreen({
  currentUser,
  summary,
  loadingSummary,
  onConsentRevoked,
}) {
  const [confirmRevoke, setConfirmRevoke] = useState(false);
  const [revoking, setRevoking] = useState(false);
  const [revokeError, setRevokeError] = useState(null);

  const handleRevoke = async () => {
    setRevoking(true);
    setRevokeError(null);
    try {
      await revokeConsent();
      setConfirmRevoke(false);
      await onConsentRevoked();
    } catch (err) {
      setRevokeError(err.message || 'Consent revocation failed.');
    } finally {
      setRevoking(false);
    }
  };

  return (
    <div className="flex flex-col flex-1 animate-fade-in">
      <header className="sticky top-0 z-20 bg-dark-background px-page-margin pt-gutter-lg pb-gutter-md flex items-center justify-between">
        <h1 className="font-headline text-headline-lg-mobile text-dark-on-surface">
          Privacy &amp; Risk
        </h1>
        <span className="inline-flex items-center gap-1 rounded-full bg-success-container text-on-success-container px-gutter-md py-1 font-label text-label-sm">
          <span
            className="material-symbols-outlined text-[14px]"
            style={{ fontVariationSettings: "'FILL' 1" }}
            aria-hidden="true"
          >
            verified_user
          </span>
          {currentUser?.consent_active ? 'Safe' : 'Revoked'}
        </span>
      </header>

      <main className="flex-1 px-page-margin pb-28 flex flex-col gap-section">
        {/* Biometric Security Summary */}
        <section className="rounded-xl bg-dark-surface-container border border-dark-outline-variant p-gutter-xl flex flex-col gap-gutter-md">
          <div className="flex items-center gap-gutter-md">
            <div className="w-11 h-11 rounded-full bg-success-container text-success flex items-center justify-center shrink-0">
              <span
                className="material-symbols-outlined text-headline-lg-mobile"
                style={{ fontVariationSettings: "'FILL' 1" }}
                aria-hidden="true"
              >
                shield
              </span>
            </div>
            <div>
              <h2 className="font-title text-title-md text-dark-on-surface">
                Biometric Vault Active
              </h2>
              <p className="font-body text-body-md text-dark-on-surface-variant">
                AES-encrypted 512-D template · Universal discovery consent{' '}
                {currentUser?.consent_granted_at
                  ? `granted ${formatTimestamp(currentUser.consent_granted_at)}`
                  : 'active'}
              </p>
            </div>
          </div>

          <div className="flex flex-wrap gap-gutter-sm">
            <StatusChip icon="lock" text="AES-256 Embeddings" />
            <StatusChip icon="visibility" text="Passive Liveness" />
            <StatusChip icon="key" text="Single-Use Scan Tokens" />
          </div>
        </section>

        {/* Security & Risk Audit Trail */}
        <section className="flex flex-col gap-gutter-md">
          <div className="flex items-center justify-between">
            <h2 className="font-title text-title-lg text-dark-on-surface">
              Your Security &amp; Risk Audit Trail
            </h2>
          </div>

          {loadingSummary ? (
            <p className="font-body text-body-md text-dark-on-surface-variant">
              Loading audit trail…
            </p>
          ) : !summary || summary.audit_events.length === 0 ? (
            <div className="rounded-xl bg-dark-surface-container border border-dark-outline-variant p-gutter-lg">
              <p className="font-body text-body-md text-dark-on-surface-variant">
                No audit events recorded yet.
              </p>
            </div>
          ) : (
            <div className="rounded-xl bg-dark-surface-container border border-dark-outline-variant divide-y divide-dark-outline-variant">
              {summary.audit_events.map((ev) => (
                <div key={ev.event_id} className="px-gutter-lg py-gutter-md flex flex-col gap-1">
                  <div className="flex items-center justify-between gap-gutter-sm">
                    <span className="font-mono text-mono-md text-dark-on-surface truncate">
                      {ev.event_type}
                    </span>
                    <span
                      className={`rounded-full px-gutter-sm py-0.5 font-label text-label-sm shrink-0 ${
                        ev.outcome === 'success'
                          ? 'bg-success-container text-on-success-container'
                          : ev.outcome === 'blocked' || ev.outcome === 'locked' || ev.outcome === 'rejected'
                            ? 'bg-dark-on-error text-dark-error'
                            : 'bg-on-warning text-warning'
                      }`}
                    >
                      {ev.outcome}
                    </span>
                  </div>
                  <p className="font-label text-label-md text-dark-on-surface-variant">
                    {formatTimestamp(ev.created_at)}
                  </p>
                </div>
              ))}
            </div>
          )}
        </section>

        {/* GDPR Biometric Erasure */}
        {currentUser?.consent_active && (
          <section className="rounded-xl border border-dark-error/40 bg-dark-surface-container p-gutter-xl flex flex-col gap-gutter-md">
            <div className="flex items-center gap-gutter-sm text-dark-error">
              <span className="material-symbols-outlined text-title-lg" aria-hidden="true">
                delete_forever
              </span>
              <h2 className="font-title text-title-md">GDPR Biometric Erasure</h2>
            </div>

            <p className="font-body text-body-md text-dark-on-surface-variant">
              Revoking consent permanently deletes your encrypted 512-D facial template from the universal registry, closes your wallet, and signs out your session.
            </p>

            {revokeError && (
              <p className="font-label text-label-md text-dark-error">{revokeError}</p>
            )}

            {!confirmRevoke ? (
              <button
                type="button"
                onClick={() => setConfirmRevoke(true)}
                className="self-start rounded-full border border-dark-error/50 px-gutter-lg py-2 font-label text-label-lg text-dark-error hover:bg-dark-on-error/40 transition-colors duration-state-change"
              >
                Revoke Biometric Consent
              </button>
            ) : (
              <div className="flex flex-wrap items-center gap-gutter-sm">
                <button
                  type="button"
                  disabled={revoking}
                  onClick={handleRevoke}
                  className="rounded-full bg-dark-error text-dark-on-error px-gutter-lg py-2 font-label text-label-lg hover:opacity-90 disabled:opacity-50"
                >
                  {revoking ? 'Erasing…' : 'Confirm Permanent Erasure'}
                </button>
                <button
                  type="button"
                  onClick={() => setConfirmRevoke(false)}
                  className="rounded-full border border-dark-outline-variant px-gutter-lg py-2 font-label text-label-lg text-dark-on-surface hover:bg-dark-surface-container-high"
                >
                  Cancel
                </button>
              </div>
            )}
          </section>
        )}
      </main>
    </div>
  );
}

function StatusChip({ icon, text }) {
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full bg-dark-surface-container-high border border-dark-outline-variant px-gutter-md py-1.5 font-label text-label-md text-dark-on-surface">
      <span className="material-symbols-outlined text-ice-blue text-body-md" aria-hidden="true">
        {icon}
      </span>
      {text}
    </span>
  );
}
