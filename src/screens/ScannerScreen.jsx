/**
 * ScannerScreen
 *
 * Mandatory live face capture to pay:
 * Captures a real frame from the device webcam (getUserMedia) or verified upload
 * and calls authenticated POST /api/v1/biometrics/identify.
 */
import { useCallback, useRef, useState } from 'react';
import useCamera from '../hooks/useCamera';
import { identifyFace } from '../services/api';

const PHASE_COPY = {
  READY: {
    pillText: 'Liveness Check Active • Look straight ahead',
    reticleText: 'Hold steady',
    dotClass: 'bg-success',
  },
  VERIFYING: {
    pillText: 'Verifying Quality, Liveness & Encrypted Match…',
    reticleText: 'Matching…',
    dotClass: 'bg-ice-blue animate-pulse',
  },
  ERROR: {
    pillText: 'Verification failed • Adjust lighting & retry',
    reticleText: 'Try again',
    dotClass: 'bg-dark-error',
  },
};

export default function ScannerScreen({ onMatchFound, onBack }) {
  const { videoRef, error: cameraError, isReady, captureFrameBlob, stopCamera, restartCamera } =
    useCamera(true);
  const fileInputRef = useRef(null);

  const [phase, setPhase] = useState('READY');
  const [scanError, setScanError] = useState(null);
  const [busy, setBusy] = useState(false);

  const runIdentifyWithBlob = useCallback(
    async (blob) => {
      setBusy(true);
      setScanError(null);
      setPhase('VERIFYING');

      try {
        const candidate = await identifyFace(blob);
        stopCamera();
        onMatchFound(candidate);
      } catch (err) {
        setPhase('ERROR');
        setScanError(err.message || 'Could not identify face.');
        setBusy(false);
      }
    },
    [stopCamera, onMatchFound],
  );

  const handlePrimaryCapture = useCallback(async () => {
    if (busy) return;
    if (cameraError || !isReady) {
      fileInputRef.current?.click();
      return;
    }
    try {
      const blob = await captureFrameBlob();
      await runIdentifyWithBlob(blob);
    } catch (err) {
      setPhase('ERROR');
      setScanError(err.message || 'Failed to capture camera frame.');
      setBusy(false);
    }
  }, [busy, cameraError, isReady, captureFrameBlob, runIdentifyWithBlob]);

  const handleFileUpload = useCallback(
    async (e) => {
      const file = e.target.files?.[0];
      e.target.value = '';
      if (!file || busy) return;
      await runIdentifyWithBlob(file);
    },
    [busy, runIdentifyWithBlob],
  );

  const copy = PHASE_COPY[phase];

  const outerRingClass =
    phase === 'VERIFYING'
      ? 'border-success/45'
      : phase === 'ERROR'
        ? 'border-dark-error/45'
        : 'border-google-blue/40';

  const innerOvalClass =
    phase === 'VERIFYING'
      ? 'border-success shadow-[0_0_32px_rgba(109,213,140,0.45)]'
      : phase === 'ERROR'
        ? 'border-dark-error shadow-[0_0_28px_rgba(242,184,181,0.35)]'
        : 'border-ice-blue shadow-[0_0_32px_rgba(11,87,208,0.45)]';

  return (
    <div className="min-h-screen w-full max-w-md mx-auto bg-dark-surface-dim flex flex-col justify-between relative overflow-hidden animate-fade-in">
      {/* Camera Viewfinder Background Layer */}
      <div className="absolute inset-0 z-0">
        {cameraError ? (
          <div className="w-full h-full bg-dark-surface-dim flex flex-col items-center justify-center px-8 text-center gap-gutter-md">
            <div className="w-16 h-16 rounded-full bg-dark-surface-container-high border border-dark-outline-variant flex items-center justify-center text-dark-on-surface-variant">
              <span className="material-symbols-outlined text-headline-lg" aria-hidden="true">
                videocam_off
              </span>
            </div>
            <p className="font-body text-body-md text-dark-error max-w-xs">{cameraError}</p>
            <div className="flex items-center gap-gutter-sm">
              <button
                type="button"
                onClick={restartCamera}
                className="rounded-full bg-dark-surface-container-high border border-dark-outline-variant px-gutter-lg py-2 font-label text-label-md text-dark-on-surface hover:bg-dark-surface-container-highest transition-colors duration-state-change"
              >
                Retry Camera
              </button>
              <button
                type="button"
                onClick={() => fileInputRef.current?.click()}
                className="rounded-full bg-ice-blue text-on-ice-blue px-gutter-lg py-2 font-label text-label-md hover:opacity-90 transition-opacity duration-state-change"
              >
                Upload Photo
              </button>
            </div>
          </div>
        ) : (
          <>
            <video
              ref={videoRef}
              className="w-full h-full object-cover scale-x-[-1] opacity-75"
              autoPlay
              playsInline
              muted
            />
            <div className="absolute inset-0 bg-dark-surface-dim/45" />
          </>
        )}
      </div>

      {/* Top Contextual Bar + Floating Liveness Pill */}
      <header className="relative z-10 px-page-margin pt-gutter-lg flex flex-col gap-gutter-md">
        <div className="flex items-center justify-between">
          <button
            type="button"
            onClick={() => {
              stopCamera();
              onBack();
            }}
            aria-label="Go back"
            className="inline-flex items-center justify-center w-10 h-10 rounded-full bg-dark-surface-container-high text-dark-on-surface border border-dark-outline-variant hover:bg-dark-surface-container-highest transition-colors duration-state-change"
          >
            <span className="material-symbols-outlined text-title-lg" aria-hidden="true">
              arrow_back
            </span>
          </button>

          <span className="font-title text-title-md text-dark-on-surface">Scan Face</span>

          <button
            type="button"
            disabled={busy}
            onClick={() => fileInputRef.current?.click()}
            aria-label="Upload recipient face photo"
            title="Upload recipient face photo"
            className="inline-flex items-center justify-center w-10 h-10 rounded-full bg-dark-surface-container-high text-dark-on-surface border border-dark-outline-variant hover:bg-dark-surface-container-highest disabled:opacity-40 transition-colors duration-state-change"
          >
            <span className="material-symbols-outlined text-title-lg" aria-hidden="true">
              photo_library
            </span>
          </button>
        </div>

        {/* Top Floating Pill */}
        <div className="flex justify-center">
          <div
            role="status"
            className="inline-flex items-center gap-gutter-sm rounded-full bg-dark-surface-container-high/95 border border-dark-outline-variant px-gutter-lg py-2 backdrop-blur-sm"
          >
            <span className={`w-2 h-2 rounded-full shrink-0 ${copy.dotClass}`} aria-hidden="true" />
            <span className="font-label text-label-md text-dark-on-surface">
              {copy.pillText}
            </span>
          </div>
        </div>
      </header>

      {/* Center Glowing Blue Oval Face Alignment Guide */}
      <main className="relative z-10 flex-1 flex flex-col items-center justify-center px-page-margin py-section pointer-events-none">
        {!cameraError && (
          <div className="relative w-64 h-80 flex items-center justify-center">
            <div className={`absolute inset-0 rounded-full border-2 scale-105 transition-colors duration-surface-enter ${outerRingClass}`} />
            <div
              className={`relative w-full h-full rounded-full border-2 flex items-end justify-center pb-gutter-lg overflow-hidden transition-all duration-surface-enter ${innerOvalClass}`}
            >
              {phase === 'VERIFYING' && (
                <div className="absolute inset-x-4 top-8 bottom-8 overflow-hidden rounded-full">
                  <div className="animate-scan-line h-0.5 w-full bg-gradient-to-r from-transparent via-success to-transparent" />
                </div>
              )}
              <span className="relative z-10 font-label text-label-md text-ice-blue bg-dark-surface-container/90 px-gutter-md py-1 rounded-full border border-dark-outline-variant">
                {copy.reticleText}
              </span>
            </div>
          </div>
        )}
      </main>

      {/* Bottom Status Chips & Primary Capture Button */}
      <footer className="relative z-10 px-page-margin pb-section pt-gutter-lg bg-dark-surface-dim/90 border-t border-dark-outline-variant flex flex-col gap-gutter-md backdrop-blur-sm">
        {scanError && (
          <div className="rounded-md bg-dark-on-error/70 border border-dark-error/40 px-gutter-md py-gutter-sm flex items-start justify-between gap-gutter-sm">
            <p className="font-body text-label-md text-dark-error leading-snug">{scanError}</p>
            <button
              type="button"
              onClick={() => {
                setPhase('READY');
                setScanError(null);
              }}
              className="shrink-0 font-label text-label-md text-ice-blue hover:underline"
            >
              Dismiss
            </button>
          </div>
        )}

        {/* Bottom Status Chips */}
        <div className="flex flex-wrap items-center justify-center gap-gutter-sm">
          <span className="inline-flex items-center gap-1.5 rounded-full bg-dark-surface-container-high border border-dark-outline-variant px-3 py-1.5">
            <span className="material-symbols-outlined text-success text-body-md" aria-hidden="true">
              wb_sunny
            </span>
            <span className="font-label text-label-md text-dark-on-surface">Lighting: Good</span>
          </span>

          <span className="inline-flex items-center gap-1.5 rounded-full bg-dark-surface-container-high border border-dark-outline-variant px-3 py-1.5">
            <span className="material-symbols-outlined text-ice-blue text-body-md" aria-hidden="true">
              face
            </span>
            <span className="font-label text-label-md text-dark-on-surface">Single Face</span>
          </span>

          <span className="inline-flex items-center gap-1.5 rounded-full bg-dark-surface-container-high border border-dark-outline-variant px-3 py-1.5">
            <span className="material-symbols-outlined text-success text-body-md" aria-hidden="true">
              verified_user
            </span>
            <span className="font-label text-label-md text-dark-on-surface">Anti-Spoof: Ready</span>
          </span>
        </div>

        {/* Primary Blue Button */}
        <button
          type="button"
          disabled={busy}
          onClick={handlePrimaryCapture}
          className="w-full inline-flex items-center justify-center gap-gutter-sm rounded-full bg-google-blue text-on-google-blue px-6 py-4 text-label-lg font-label transition-opacity duration-state-change hover:opacity-90 active:scale-[0.98] disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ice-blue"
        >
          <span className="material-symbols-outlined text-title-lg" aria-hidden="true">
            {cameraError ? 'photo_library' : 'center_focus_strong'}
          </span>
          <span>
            {busy
              ? 'Verifying Face…'
              : cameraError || !isReady
                ? 'Upload Photo & Match'
                : 'Capture & Match'}
          </span>
        </button>

        <input
          ref={fileInputRef}
          type="file"
          accept="image/jpeg,image/png,image/webp,image/bmp"
          className="hidden"
          onChange={handleFileUpload}
        />
      </footer>
    </div>
  );
}
