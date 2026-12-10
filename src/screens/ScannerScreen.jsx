/**
 * ScannerScreen
 *
 * Captures a real face frame from the webcam (or uploaded photo) and calls
 * POST /api/v1/biometrics/identify for quality, liveness, and encrypted
 * vector matching.
 */
import { useCallback, useRef, useState } from 'react';
import useCamera from '../hooks/useCamera';
import { identifyFace } from '../services/api';

const PHASE_COPY = {
  READY: {
    text: "Center the recipient's face inside the oval with both eyes open",
    badge: 'bg-gray-900/85 text-gray-100 border border-white/15',
  },
  VERIFYING: {
    text: 'Checking quality, liveness & encrypted face match…',
    badge: 'bg-brand-600/90 text-white border border-brand-400/40',
  },
  ERROR: {
    text: 'Verification failed — adjust lighting and try again',
    badge: 'bg-red-600/90 text-white border border-red-400/40',
  },
};

export default function ScannerScreen({
  activePayer,
  walletCount,
  onMatchFound,
  onGoEnroll,
}) {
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

        if (activePayer && candidate.userId === activePayer.user_id) {
          setPhase('ERROR');
          setScanError(
            `You scanned your own face (${candidate.displayName}). Scan the person you want to pay, or switch your active payer wallet first.`,
          );
          setBusy(false);
          return;
        }

        stopCamera();
        onMatchFound(candidate);
      } catch (err) {
        setPhase('ERROR');
        setScanError(err.message || 'Could not identify face.');
        setBusy(false);
      }
    },
    [activePayer, stopCamera, onMatchFound],
  );

  const handleCameraCapture = useCallback(async () => {
    if (busy || !isReady) return;
    try {
      const blob = await captureFrameBlob();
      await runIdentifyWithBlob(blob);
    } catch (err) {
      setPhase('ERROR');
      setScanError(err.message || 'Failed to capture camera frame.');
      setBusy(false);
    }
  }, [busy, isReady, captureFrameBlob, runIdentifyWithBlob]);

  const handleFileUpload = useCallback(
    async (e) => {
      const file = e.target.files?.[0];
      e.target.value = '';
      if (!file || busy) return;
      await runIdentifyWithBlob(file);
    },
    [busy, runIdentifyWithBlob],
  );

  const banner = PHASE_COPY[phase];

  return (
    <div className="flex flex-col gap-4">
      {/* Onboarding hint if fewer than 2 users are enrolled */}
      {walletCount < 2 && (
        <div className="rounded-2xl border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-xs text-amber-200 flex items-center justify-between gap-3">
          <div>
            <p className="font-semibold text-amber-100">
              {walletCount === 0
                ? 'No enrolled faces yet'
                : 'Only 1 enrolled user found'}
            </p>
            <p className="mt-0.5 text-amber-200/80">
              Enroll at least 2 users (Payer + Recipient) to scan and transfer money.
            </p>
          </div>
          <button
            type="button"
            onClick={() => {
              stopCamera();
              onGoEnroll();
            }}
            className="shrink-0 rounded-xl bg-amber-500 px-3 py-2 text-xs font-semibold text-gray-950 hover:bg-amber-400 transition"
          >
            + Enroll
          </button>
        </div>
      )}

      {/* Camera Viewport Card */}
      <div className="relative aspect-[4/5] max-h-[500px] w-full overflow-hidden rounded-3xl border border-white/10 bg-gray-950 shadow-2xl">
        {cameraError ? (
          <div className="flex h-full flex-col items-center justify-center gap-4 px-6 text-center">
            <CameraOffIcon />
            <div>
              <p className="text-sm font-medium text-red-400">{cameraError}</p>
              <p className="mt-1 text-xs text-gray-400">
                Allow webcam access or upload a face photo below to identify a recipient.
              </p>
            </div>
            <div className="flex flex-wrap justify-center gap-2">
              <button
                type="button"
                onClick={restartCamera}
                className="rounded-xl border border-white/15 bg-white/5 px-4 py-2 text-xs font-semibold text-gray-200 hover:bg-white/10 transition"
              >
                Retry Camera
              </button>
              <button
                type="button"
                onClick={() => fileInputRef.current?.click()}
                className="rounded-xl bg-brand-600 px-4 py-2 text-xs font-semibold text-white hover:bg-brand-500 transition"
              >
                Upload Photo
              </button>
            </div>
          </div>
        ) : (
          <>
            <video
              ref={videoRef}
              className="absolute inset-0 h-full w-full object-cover scale-x-[-1]"
              autoPlay
              playsInline
              muted
            />

            <div className="face-oval-overlay" />

            <div
              className={`face-oval-ring ${
                phase === 'VERIFYING' ? 'detected' : phase === 'ERROR' ? 'error' : ''
              }`}
            />

            {phase === 'VERIFYING' && (
              <div className="pointer-events-none absolute top-[18%] left-[22%] right-[22%] h-[48%] overflow-hidden rounded-full">
                <div className="animate-scan-line h-0.5 w-full bg-gradient-to-r from-transparent via-emerald-400 to-transparent" />
              </div>
            )}
          </>
        )}

        {/* Top Status Pill */}
        <div className="pointer-events-none absolute top-4 inset-x-4 z-20 flex justify-center">
          <div
            className={`rounded-full px-4 py-1.5 text-xs font-medium shadow-lg backdrop-blur transition-colors ${banner.badge}`}
          >
            {banner.text}
          </div>
        </div>

        {/* Bottom Action Bar inside viewport */}
        <div className="absolute bottom-0 inset-x-0 z-20 flex items-center justify-center gap-5 bg-gradient-to-t from-black/90 via-black/60 to-transparent px-4 pb-5 pt-10">
          <button
            type="button"
            disabled={busy}
            onClick={() => fileInputRef.current?.click()}
            className="rounded-xl border border-white/20 bg-gray-900/80 px-3.5 py-2.5 text-xs font-semibold text-gray-200 backdrop-blur hover:bg-gray-800 disabled:opacity-40 transition"
          >
            Upload Photo
          </button>

          <button
            type="button"
            disabled={busy || !isReady || Boolean(cameraError)}
            onClick={handleCameraCapture}
            className="group relative flex h-[68px] w-[68px] items-center justify-center rounded-full border-[3px] border-white/85 transition-transform active:scale-90 disabled:opacity-40"
            aria-label="Scan face"
            title={isReady ? 'Scan recipient face' : 'Waiting for camera'}
          >
            <span className="block h-[52px] w-[52px] rounded-full bg-white transition-colors group-hover:bg-brand-200" />
            {busy && (
              <span className="absolute inset-[-6px] animate-spin-slow rounded-full border-[3px] border-transparent border-t-emerald-400" />
            )}
          </button>

          <button
            type="button"
            disabled={busy}
            onClick={() => {
              setPhase('READY');
              setScanError(null);
            }}
            className="rounded-xl border border-white/20 bg-gray-900/80 px-3.5 py-2.5 text-xs font-semibold text-gray-200 backdrop-blur hover:bg-gray-800 disabled:opacity-40 transition"
          >
            Reset
          </button>
        </div>

        <input
          ref={fileInputRef}
          type="file"
          accept="image/jpeg,image/png,image/webp,image/bmp"
          className="hidden"
          onChange={handleFileUpload}
        />
      </div>

      {/* Detailed biometric error feedback */}
      {scanError && (
        <div className="rounded-2xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-300">
          <p className="font-semibold text-red-200">Scan Rejected</p>
          <p className="mt-1 text-xs leading-relaxed text-red-300/90">{scanError}</p>
        </div>
      )}

      {/* Security reminder strip */}
      <div className="flex flex-wrap items-center justify-center gap-2 text-[11px] text-gray-400">
        <span className="rounded-full bg-white/5 px-2.5 py-1 border border-white/10">
          Passive Liveness Anti-Spoof
        </span>
        <span className="rounded-full bg-white/5 px-2.5 py-1 border border-white/10">
          Encrypted 512-d Embeddings
        </span>
        <span className="rounded-full bg-white/5 px-2.5 py-1 border border-white/10">
          Single-Use Signed Scan Token
        </span>
      </div>
    </div>
  );
}

function CameraOffIcon() {
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      className="h-14 w-14 text-gray-600"
      fill="none"
      viewBox="0 0 24 24"
      stroke="currentColor"
      strokeWidth={1.3}
    >
      <path
        strokeLinecap="round"
        strokeLinejoin="round"
        d="M15.232 5.232a2 2 0 00-1.414-.586h-3.636a2 2 0 00-1.414.586L7.05 7H4a2 2 0 00-2 2v8a2 2 0 002 2h10M18 13v4a2 2 0 01-2 2h-1M22 22L2 2m13 13a3 3 0 10-4.243-4.243"
      />
    </svg>
  );
}
