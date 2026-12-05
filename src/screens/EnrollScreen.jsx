/**
 * EnrollScreen
 *
 * Enrolls a new participant with:
 *   1. Display name
 *   2. Custom 4–8 digit security PIN (stored with bcrypt)
 *   3. Explicit biometric consent confirmation
 *   4. Face capture (live webcam snapshot OR uploaded photo)
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import useCamera from '../hooks/useCamera';
import { enrollUser, formatCurrency } from '../services/api';

export default function EnrollScreen({ onEnrolled, onGoScan }) {
  const [mode, setMode] = useState('upload'); // 'camera' | 'upload'
  const { videoRef, error: cameraError, isReady, captureFrameBlob, stopCamera } =
    useCamera(mode === 'camera');

  const fileInputRef = useRef(null);

  const [displayName, setDisplayName] = useState('');
  const [pin, setPin] = useState('1234');
  const [confirmPin, setConfirmPin] = useState('1234');
  const [consentGiven, setConsentGiven] = useState(false);

  const [imageBlob, setImageBlob] = useState(null);
  const [previewUrl, setPreviewUrl] = useState(null);

  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState(null);
  const [successInfo, setSuccessInfo] = useState(null);

  useEffect(() => {
    return () => {
      if (previewUrl) URL.revokeObjectURL(previewUrl);
    };
  }, [previewUrl]);

  const setSelectedImage = useCallback(
    (blob) => {
      if (previewUrl) URL.revokeObjectURL(previewUrl);
      setImageBlob(blob);
      setPreviewUrl(URL.createObjectURL(blob));
      setError(null);
    },
    [previewUrl],
  );

  const handleCapturePhoto = useCallback(async () => {
    try {
      const blob = await captureFrameBlob();
      setSelectedImage(blob);
      stopCamera();
      setMode('upload');
    } catch (err) {
      setError(err.message || 'Could not capture frame.');
    }
  }, [captureFrameBlob, setSelectedImage, stopCamera]);

  const handleFileChange = (e) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (file) {
      setSelectedImage(file);
    }
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError(null);
    setSuccessInfo(null);

    if (displayName.trim().length < 2) {
      setError('Display name must be at least 2 characters.');
      return;
    }
    if (!/^\d{4,8}$/.test(pin)) {
      setError('Security PIN must be 4 to 8 numeric digits.');
      return;
    }
    if (pin !== confirmPin) {
      setError('PIN and Confirm PIN do not match.');
      return;
    }
    if (!consentGiven) {
      setError('Please confirm explicit biometric consent before enrolling.');
      return;
    }
    if (!imageBlob) {
      setError('Please capture a live face frame or upload a clear face photo.');
      return;
    }

    try {
      setSubmitting(true);
      const res = await enrollUser({
        displayName,
        consentGiven,
        pin,
        imageBlob,
      });
      setSuccessInfo(res);
      setDisplayName('');
      setConsentGiven(false);
      setImageBlob(null);
      if (previewUrl) URL.revokeObjectURL(previewUrl);
      setPreviewUrl(null);
      onEnrolled(res);
    } catch (err) {
      setError(err.message || 'Enrollment failed.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="space-y-5 animate-fade-in">
      <div>
        <h2 className="text-lg font-bold text-white">Enroll Face & Wallet</h2>
        <p className="text-xs text-gray-400 mt-0.5">
          Creates an encrypted 512-d facial template, bcrypt-hashed PIN, and a $1,000.00 demo wallet.
        </p>
      </div>

      {successInfo && (
        <div className="rounded-2xl border border-emerald-500/35 bg-emerald-500/10 p-4 text-xs text-emerald-200 space-y-2">
          <div className="flex items-center justify-between">
            <span className="font-bold text-emerald-100 text-sm">
              Enrolled {successInfo.display_name}!
            </span>
            <span className="font-mono text-emerald-300">
              {formatCurrency(successInfo.initial_balance)}
            </span>
          </div>
          <p className="text-emerald-200/80">
            Wallet ID: <span className="font-mono">{successInfo.masked_id}</span> · Encrypted biometric template stored.
          </p>
          <button
            type="button"
            onClick={onGoScan}
            className="mt-1 rounded-xl bg-emerald-500 px-3.5 py-2 text-xs font-semibold text-gray-950 hover:bg-emerald-400 transition"
          >
            Go to Scan & Pay →
          </button>
        </div>
      )}

      <form
        onSubmit={handleSubmit}
        className="rounded-3xl border border-white/10 bg-gray-900/80 p-5 space-y-4 shadow-xl"
      >
        {/* Face Capture / Upload Section */}
        <div>
          <div className="flex items-center justify-between mb-2">
            <label className="text-xs font-semibold uppercase tracking-wider text-gray-400">
              Face Photo (Single Clear Face)
            </label>
            <div className="inline-flex rounded-xl border border-white/10 bg-gray-950 p-0.5 text-xs">
              <button
                type="button"
                onClick={() => setMode('camera')}
                className={`rounded-lg px-2.5 py-1 font-medium transition ${
                  mode === 'camera' ? 'bg-brand-600 text-white' : 'text-gray-400 hover:text-white'
                }`}
              >
                Use Camera
              </button>
              <button
                type="button"
                onClick={() => {
                  stopCamera();
                  setMode('upload');
                }}
                className={`rounded-lg px-2.5 py-1 font-medium transition ${
                  mode === 'upload' ? 'bg-brand-600 text-white' : 'text-gray-400 hover:text-white'
                }`}
              >
                Upload Photo
              </button>
            </div>
          </div>

          {mode === 'camera' ? (
            <div className="relative aspect-video w-full overflow-hidden rounded-2xl border border-white/15 bg-black">
              {cameraError ? (
                <div className="flex h-full flex-col items-center justify-center p-4 text-center">
                  <p className="text-xs text-red-400">{cameraError}</p>
                </div>
              ) : (
                <>
                  <video
                    ref={videoRef}
                    className="h-full w-full object-cover scale-x-[-1]"
                    autoPlay
                    playsInline
                    muted
                  />
                  <div className="absolute bottom-3 inset-x-0 flex justify-center">
                    <button
                      type="button"
                      disabled={!isReady}
                      onClick={handleCapturePhoto}
                      className="rounded-full bg-white px-4 py-2 text-xs font-bold text-gray-950 shadow-lg hover:bg-brand-100 disabled:opacity-40"
                    >
                      Capture Snapshot
                    </button>
                  </div>
                </>
              )}
            </div>
          ) : (
            <div
              onClick={() => fileInputRef.current?.click()}
              className="flex cursor-pointer flex-col items-center justify-center rounded-2xl border border-dashed border-white/20 bg-gray-950/70 p-4 hover:border-brand-400/60 transition"
            >
              {previewUrl ? (
                <div className="flex items-center gap-4 w-full">
                  <img
                    src={previewUrl}
                    alt="Face preview"
                    className="h-20 w-20 rounded-xl object-cover border border-white/15"
                  />
                  <div className="text-left">
                    <p className="text-sm font-semibold text-white">Face photo ready</p>
                    <p className="text-xs text-gray-400">Click to choose a different photo</p>
                  </div>
                </div>
              ) : (
                <div className="py-4 text-center">
                  <p className="text-sm font-medium text-gray-200">Click to select a face photo</p>
                  <p className="mt-1 text-xs text-gray-500">
                    JPEG, PNG, WEBP or BMP · Good lighting, single frontal face
                  </p>
                </div>
              )}
            </div>
          )}

          <input
            ref={fileInputRef}
            type="file"
            accept="image/jpeg,image/png,image/webp,image/bmp"
            className="hidden"
            onChange={handleFileChange}
          />
        </div>

        {/* Display Name */}
        <div>
          <label
            htmlFor="enroll-name"
            className="block text-xs font-semibold uppercase tracking-wider text-gray-400 mb-1.5"
          >
            Display Name
          </label>
          <input
            id="enroll-name"
            type="text"
            required
            minLength={2}
            maxLength={120}
            placeholder="e.g. Aisha Patel"
            value={displayName}
            onChange={(e) => setDisplayName(e.target.value)}
            className="w-full rounded-xl border border-white/15 bg-white/5 px-3.5 py-2.5 text-sm text-white placeholder-gray-500 outline-none focus:border-brand-500"
          />
        </div>

        {/* Custom Security PIN */}
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label
              htmlFor="enroll-pin"
              className="block text-xs font-semibold uppercase tracking-wider text-gray-400 mb-1.5"
            >
              Security PIN (4–8 digits)
            </label>
            <input
              id="enroll-pin"
              type="password"
              inputMode="numeric"
              maxLength={8}
              value={pin}
              onChange={(e) => setPin(e.target.value.replace(/\D/g, '').slice(0, 8))}
              className="w-full rounded-xl border border-white/15 bg-white/5 px-3.5 py-2.5 font-mono text-sm text-white outline-none focus:border-brand-500"
            />
          </div>
          <div>
            <label
              htmlFor="enroll-pin-confirm"
              className="block text-xs font-semibold uppercase tracking-wider text-gray-400 mb-1.5"
            >
              Confirm PIN
            </label>
            <input
              id="enroll-pin-confirm"
              type="password"
              inputMode="numeric"
              maxLength={8}
              value={confirmPin}
              onChange={(e) => setConfirmPin(e.target.value.replace(/\D/g, '').slice(0, 8))}
              className="w-full rounded-xl border border-white/15 bg-white/5 px-3.5 py-2.5 font-mono text-sm text-white outline-none focus:border-brand-500"
            />
          </div>
        </div>

        {/* Consent Checkbox */}
        <label className="flex items-start gap-3 rounded-2xl border border-white/10 bg-white/[0.03] p-3.5 cursor-pointer">
          <input
            type="checkbox"
            checked={consentGiven}
            onChange={(e) => setConsentGiven(e.target.checked)}
            className="mt-0.5 h-4 w-4 rounded border-gray-600 text-brand-600 focus:ring-brand-500"
          />
          <span className="text-xs leading-relaxed text-gray-300">
            I explicitly consent to storing my encrypted facial embedding for Face-to-Pay identification. I understand I can permanently erase my biometric template at any time.
          </span>
        </label>

        {error && (
          <div className="rounded-xl border border-red-500/30 bg-red-500/10 px-3.5 py-2.5 text-xs text-red-300">
            {error}
          </div>
        )}

        <button
          type="submit"
          disabled={submitting}
          className="w-full rounded-2xl bg-brand-600 py-3 text-sm font-semibold text-white shadow-lg shadow-brand-600/25 hover:bg-brand-500 disabled:opacity-40 transition"
        >
          {submitting ? 'Enrolling & Encrypting…' : 'Enroll Face & Create Wallet'}
        </button>
      </form>
    </div>
  );
}
