/**
 * CandidateConfirmationScreen
 *
 * Explicit Step 1 confirmation gate after live face match:
 * Displays matched candidate's Name, Masked Handle (omk***@facetopay), and Match Confidence Score.
 */
import Avatar from '../components/Avatar';
import { formatFacetopayHandle, maskAccountId } from '../services/api';

export default function CandidateConfirmationScreen({ candidate, onConfirm, onReject }) {
  const masked = candidate.maskedId || maskAccountId(candidate.id);
  const handle = candidate.handle || formatFacetopayHandle(candidate.displayName, masked);
  const pct = (Number(candidate.confidence || 0) * 100).toFixed(1);

  return (
    <div className="min-h-screen w-full max-w-md mx-auto bg-dark-background flex flex-col animate-fade-in">
      <header className="px-page-margin pt-gutter-lg pb-gutter-md flex items-center justify-between">
        <button
          type="button"
          onClick={onReject}
          aria-label="Go back"
          className="inline-flex items-center justify-center w-10 h-10 rounded-full bg-dark-surface-container-high text-dark-on-surface hover:bg-dark-surface-container-highest transition-colors duration-state-change"
        >
          <span className="material-symbols-outlined text-title-lg" aria-hidden="true">
            arrow_back
          </span>
        </button>

        <h1 className="font-title text-title-md text-dark-on-surface">Recipient Match</h1>

        <div className="w-10 h-10" aria-hidden="true" />
      </header>

      <main className="flex-1 px-page-margin pb-section flex flex-col items-center justify-center">
        <article className="w-full rounded-xl bg-dark-surface-container border border-dark-outline-variant p-section flex flex-col items-center text-center gap-gutter-xl animate-slide-up">
          <div className="flex flex-col items-center gap-gutter-md">
            <Avatar
              name={candidate.displayName}
              size="lg"
              borderClass="border-2 border-ice-blue"
            />

            <span
              role="status"
              className="inline-flex items-center gap-1.5 rounded-full bg-success-container text-on-success-container px-gutter-md py-1.5"
            >
              <span
                className="material-symbols-outlined text-body-md"
                style={{ fontVariationSettings: "'FILL' 1" }}
                aria-hidden="true"
              >
                verified_user
              </span>
              <span className="font-label text-label-md tabular-nums">
                Consent Verified • {pct}% Match
              </span>
            </span>
          </div>

          <header className="flex flex-col items-center gap-gutter-xs">
            <h2 className="font-headline text-headline-lg-mobile text-dark-on-surface">
              {candidate.displayName}
            </h2>
            <p className="font-mono text-mono-md text-dark-on-surface-variant">
              {handle} • {masked}
            </p>
          </header>

          <div className="w-full rounded-md bg-dark-surface-container-high border border-dark-outline-variant px-gutter-lg py-gutter-md flex items-center justify-center gap-gutter-sm">
            <span className="material-symbols-outlined text-ice-blue text-title-md shrink-0" aria-hidden="true">
              info
            </span>
            <p className="font-body text-body-md text-dark-on-surface-variant text-pretty">
              Confirm recipient before authorizing payment
            </p>
          </div>

          <footer className="w-full flex flex-col gap-gutter-md pt-gutter-xs">
            <button
              type="button"
              onClick={onConfirm}
              className="w-full inline-flex items-center justify-center gap-2 rounded-full bg-google-blue text-on-google-blue px-6 py-4 text-label-lg font-label transition-opacity duration-state-change hover:opacity-90 active:scale-[0.98]"
            >
              <span>Confirm Recipient</span>
            </button>

            <button
              type="button"
              onClick={onReject}
              className="w-full inline-flex items-center justify-center gap-2 rounded-full bg-transparent border border-dark-outline-variant text-dark-primary px-6 py-3.5 text-label-lg font-label transition-colors duration-state-change hover:bg-dark-surface-container-high"
            >
              <span>Not them • Scan again</span>
            </button>
          </footer>
        </article>
      </main>
    </div>
  );
}
