/**
 * AuthScreen
 *
 * Dedicated Sign In / Register flow before accessing the Face-to-Pay dashboard.
 * Registration requires:
 *   - Full Name, Email, Phone Number, Password, 4-Digit Payment PIN
 *   - Explicit Biometric Consent checkbox
 *   - Mandatory Live Face Capture (webcam getUserMedia or photo upload)
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import useCamera from '../hooks/useCamera';
import { loginUser, registerUser } from '../services/api';

export default function AuthScreen({ onAuthenticated }) {
  const [authTab, setAuthTab] = useState('login'); // 'login' | 'register'

  // Login state
  const [identifier, setIdentifier] = useState('');
  const [loginPassword, setLoginPassword] = useState('');
  const [showLoginPw, setShowLoginPw] = useState(false);

  // Register state
  const [fullName, setFullName] = useState('');
  const [email, setEmail] = useState('');
  const [phoneNumber, setPhoneNumber] = useState('');
  const [password, setPassword] = useState('');
  const [showRegPw, setShowRegPw] = useState(false);
  const [pin, setPin] = useState('');
  const [consentGiven, setConsentGiven] = useState(false);

  // Mandatory face capture state
  const [captureMode, setCaptureMode] = useState('camera'); // 'camera' | 'upload'
  const [imageBlob, setImageBlob] = useState(null);
  const [previewUrl, setPreviewUrl] = useState(null);
  const fileInputRef = useRef(null);

  const cameraEnabled = authTab === 'register' && captureMode === 'camera' && !previewUrl;
  const { videoRef, error: cameraError, isReady, captureFrameBlob, stopCamera, restartCamera } =
    useCamera(cameraEnabled);

  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState(null);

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

  const handleCaptureFace = useCallback(async () => {
    try {
      const blob = await captureFrameBlob();
      setSelectedImage(blob);
      stopCamera();
    } catch (err) {
      setError(err.message || 'Could not capture camera photo.');
    }
  }, [captureFrameBlob, setSelectedImage, stopCamera]);

  const handleFileChange = (e) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (file) {
      setSelectedImage(file);
      stopCamera();
    }
  };

  const handleRetake = () => {
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    setPreviewUrl(null);
    setImageBlob(null);
    setCaptureMode('camera');
  };

  const handleLoginSubmit = async (e) => {
    e.preventDefault();
    setError(null);
    if (!identifier.trim() || !loginPassword) {
      setError('Enter your email/phone and password.');
      return;
    }
    try {
      setSubmitting(true);
      const session = await loginUser({ identifier, password: loginPassword });
      onAuthenticated(session);
    } catch (err) {
      setError(err.message || 'Sign in failed.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleRegisterSubmit = async (e) => {
    e.preventDefault();
    setError(null);

    if (fullName.trim().length < 2) {
      setError('Enter your full name (at least 2 characters).');
      return;
    }
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email.trim())) {
      setError('Enter a valid email address.');
      return;
    }
    if (!/^\+?\d{10,15}$/.test(phoneNumber.replace(/[\s\-()]/g, ''))) {
      setError('Enter a valid 10–15 digit phone number.');
      return;
    }
    if (password.length < 8) {
      setError('Password must be at least 8 characters.');
      return;
    }
    if (!/^\d{4}$/.test(pin)) {
      setError('Payment PIN must be exactly 4 numeric digits.');
      return;
    }
    if (!consentGiven) {
      setError('Please check the explicit biometric consent box to continue.');
      return;
    }
    if (!imageBlob) {
      setError('Live face capture is mandatory for universal biometric discovery.');
      return;
    }

    try {
      setSubmitting(true);
      const session = await registerUser({
        fullName,
        email,
        phoneNumber: phoneNumber.replace(/[\s\-()]/g, ''),
        password,
        pin,
        consentGiven,
        imageBlob,
      });
      stopCamera();
      onAuthenticated(session);
    } catch (err) {
      setError(err.message || 'Registration failed.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="min-h-screen w-full bg-dark-background text-dark-on-background">
      <div className="min-h-screen max-w-md mx-auto bg-dark-background px-page-margin py-section flex flex-col justify-between gap-section animate-fade-in">
        {/* Top Brand Hero */}
        <header className="flex flex-col items-center text-center gap-gutter-md pt-gutter-sm">
          <div className="w-16 h-16 flex items-center justify-center">
            <svg viewBox="0 0 96 96" className="w-full h-full" fill="none" xmlns="http://www.w3.org/2000/svg">
              <rect x="8" y="8" width="80" height="80" rx="20" fill="#1E1F20" stroke="#444746" strokeWidth="2" />
              <circle cx="48" cy="48" r="28" stroke="#0B57D0" strokeWidth="2.5" strokeDasharray="6 4" />
              <ellipse cx="48" cy="46" rx="14" ry="18" stroke="#A8C7FA" strokeWidth="2.5" />
              <circle cx="42" cy="42" r="2.2" fill="#A8C7FA" />
              <circle cx="54" cy="42" r="2.2" fill="#A8C7FA" />
              <path d="M42 52C44 54.5 52 54.5 54 52" stroke="#6DD58C" strokeWidth="2.2" strokeLinecap="round" />
            </svg>
          </div>
          <div>
            <h1 className="font-headline text-headline-lg-mobile text-dark-on-surface">
              Face-to-Pay
            </h1>
            <p className="font-body text-body-md text-dark-on-surface-variant mt-1">
              Biometric payments secured by encrypted 512-D facial identity
            </p>
          </div>

          {/* Segmented Pill Toggle */}
          <div className="w-full rounded-full bg-dark-surface-container border border-dark-outline-variant p-1 grid grid-cols-2">
            <button
              type="button"
              onClick={() => {
                setAuthTab('login');
                setError(null);
              }}
              className={`rounded-full py-2.5 font-label text-label-lg transition-colors duration-state-change ${
                authTab === 'login'
                  ? 'bg-google-blue text-on-google-blue'
                  : 'text-dark-on-surface-variant hover:text-dark-on-surface'
              }`}
            >
              Sign In
            </button>
            <button
              type="button"
              onClick={() => {
                setAuthTab('register');
                setError(null);
              }}
              className={`rounded-full py-2.5 font-label text-label-lg transition-colors duration-state-change ${
                authTab === 'register'
                  ? 'bg-google-blue text-on-google-blue'
                  : 'text-dark-on-surface-variant hover:text-dark-on-surface'
              }`}
            >
              Register &amp; Enroll
            </button>
          </div>
        </header>

        {/* Main Card */}
        <main className="flex-1 flex flex-col justify-center">
          {authTab === 'login' ? (
            <form
              onSubmit={handleLoginSubmit}
              className="rounded-xl bg-dark-surface-container border border-dark-outline-variant p-gutter-xl flex flex-col gap-gutter-lg animate-slide-up"
            >
              <div>
                <h2 className="font-title text-title-lg text-dark-on-surface">Welcome back</h2>
                <p className="font-body text-body-md text-dark-on-surface-variant mt-0.5">
                  Sign in to access your individual wallet and scan to pay.
                </p>
              </div>

              <label className="flex flex-col gap-gutter-xs">
                <span className="font-label text-label-md text-dark-on-surface-variant">
                  Email or Phone Number
                </span>
                <input
                  type="text"
                  required
                  value={identifier}
                  onChange={(e) => setIdentifier(e.target.value)}
                  placeholder="omkar@example.com or 9876543210"
                  className="w-full rounded-md bg-dark-surface-container-high border border-dark-outline-variant px-gutter-lg py-gutter-md font-body text-body-md text-dark-on-surface placeholder:text-dark-outline focus:border-ice-blue focus:ring-1 focus:ring-ice-blue focus:outline-none"
                />
              </label>

              <label className="flex flex-col gap-gutter-xs">
                <div className="flex items-center justify-between">
                  <span className="font-label text-label-md text-dark-on-surface-variant">
                    Password
                  </span>
                  <button
                    type="button"
                    onClick={() => setShowLoginPw((s) => !s)}
                    className="font-label text-label-md text-ice-blue hover:underline"
                  >
                    {showLoginPw ? 'Hide' : 'Show'}
                  </button>
                </div>
                <input
                  type={showLoginPw ? 'text' : 'password'}
                  required
                  value={loginPassword}
                  onChange={(e) => setLoginPassword(e.target.value)}
                  placeholder="Enter your password"
                  className="w-full rounded-md bg-dark-surface-container-high border border-dark-outline-variant px-gutter-lg py-gutter-md font-body text-body-md text-dark-on-surface placeholder:text-dark-outline focus:border-ice-blue focus:ring-1 focus:ring-ice-blue focus:outline-none"
                />
              </label>

              {error && (
                <div className="rounded-md bg-dark-on-error/70 border border-dark-error/40 px-gutter-md py-gutter-sm font-label text-label-md text-dark-error">
                  {error}
                </div>
              )}

              <button
                type="submit"
                disabled={submitting}
                className="w-full inline-flex items-center justify-center gap-gutter-sm rounded-full bg-google-blue text-on-google-blue px-6 py-4 text-label-lg font-label hover:opacity-90 active:scale-[0.98] disabled:opacity-50 transition-opacity duration-state-change"
              >
                <span className="material-symbols-outlined text-title-lg" aria-hidden="true">
                  login
                </span>
                <span>{submitting ? 'Signing In…' : 'Sign In'}</span>
              </button>
            </form>
          ) : (
            <form
              onSubmit={handleRegisterSubmit}
              className="rounded-xl bg-dark-surface-container border border-dark-outline-variant p-gutter-xl flex flex-col gap-gutter-md animate-slide-up"
            >
              <div>
                <h2 className="font-title text-title-lg text-dark-on-surface">
                  Create Biometric Account
                </h2>
                <p className="font-body text-body-md text-dark-on-surface-variant mt-0.5">
                  Enroll your live face so others can discover &amp; pay you securely.
                </p>
              </div>

              {/* Mandatory Live Face Enrollment */}
              <div className="flex flex-col gap-gutter-sm">
                <div className="flex items-center justify-between">
                  <span className="font-label text-label-md text-dark-on-surface-variant">
                    Mandatory Live Face Capture
                  </span>
                  {!previewUrl && (
                    <div className="inline-flex rounded-full bg-dark-surface-container-high border border-dark-outline-variant p-0.5">
                      <button
                        type="button"
                        onClick={() => setCaptureMode('camera')}
                        className={`rounded-full px-2.5 py-0.5 font-label text-label-sm ${
                          captureMode === 'camera'
                            ? 'bg-google-blue text-on-google-blue'
                            : 'text-dark-on-surface-variant'
                        }`}
                      >
                        Camera
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          stopCamera();
                          setCaptureMode('upload');
                        }}
                        className={`rounded-full px-2.5 py-0.5 font-label text-label-sm ${
                          captureMode === 'upload'
                            ? 'bg-google-blue text-on-google-blue'
                            : 'text-dark-on-surface-variant'
                        }`}
                      >
                        Upload
                      </button>
                    </div>
                  )}
                </div>

                {previewUrl ? (
                  <div className="rounded-lg bg-dark-surface-container-high border border-success/40 p-gutter-md flex items-center gap-gutter-md">
                    <img
                      src={previewUrl}
                      alt="Captured face"
                      className="w-16 h-16 rounded-full object-cover border-2 border-success shrink-0"
                    />
                    <div className="flex-1 min-w-0">
                      <p className="font-title text-title-md text-dark-on-surface">
                        Face captured
                      </p>
                      <p className="font-label text-label-md text-success">
                        Ready for 512-D template encryption
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={handleRetake}
                      className="rounded-full border border-dark-outline-variant px-gutter-md py-1.5 font-label text-label-md text-ice-blue hover:bg-dark-surface-container"
                    >
                      Retake
                    </button>
                  </div>
                ) : captureMode === 'camera' ? (
                  <div className="relative aspect-[4/3] w-full overflow-hidden rounded-lg border border-dark-outline-variant bg-dark-surface-dim">
                    {cameraError ? (
                      <div className="flex h-full flex-col items-center justify-center p-gutter-lg text-center gap-gutter-sm">
                        <span className="material-symbols-outlined text-headline-lg text-dark-on-surface-variant">
                          videocam_off
                        </span>
                        <p className="font-body text-label-md text-dark-error">{cameraError}</p>
                        <div className="flex gap-gutter-sm">
                          <button
                            type="button"
                            onClick={restartCamera}
                            className="rounded-full border border-dark-outline-variant px-gutter-md py-1.5 font-label text-label-sm text-dark-on-surface"
                          >
                            Retry
                          </button>
                          <button
                            type="button"
                            onClick={() => fileInputRef.current?.click()}
                            className="rounded-full bg-ice-blue text-on-ice-blue px-gutter-md py-1.5 font-label text-label-sm"
                          >
                            Upload Photo
                          </button>
                        </div>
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
                        <div className="pointer-events-none absolute inset-0 flex items-center justify-center">
                          <div className="w-36 h-44 rounded-full border-2 border-ice-blue/85 shadow-[0_0_24px_rgba(11,87,208,0.4)]" />
                        </div>
                        <div className="absolute bottom-3 inset-x-0 flex justify-center">
                          <button
                            type="button"
                            disabled={!isReady}
                            onClick={handleCaptureFace}
                            className="inline-flex items-center gap-1.5 rounded-full bg-google-blue text-on-google-blue px-gutter-lg py-2 font-label text-label-lg shadow-lg hover:opacity-90 disabled:opacity-40"
                          >
                            <span className="material-symbols-outlined text-title-md">photo_camera</span>
                            <span>Capture Live Face</span>
                          </button>
                        </div>
                      </>
                    )}
                  </div>
                ) : (
                  <button
                    type="button"
                    onClick={() => fileInputRef.current?.click()}
                    className="w-full rounded-lg border border-dashed border-dark-outline bg-dark-surface-container-high/60 p-gutter-lg flex flex-col items-center gap-gutter-xs text-center hover:border-ice-blue"
                  >
                    <span className="material-symbols-outlined text-headline-lg text-ice-blue">
                      add_a_photo
                    </span>
                    <span className="font-title text-title-md text-dark-on-surface">
                      Select clear frontal face photo
                    </span>
                    <span className="font-label text-label-md text-dark-on-surface-variant">
                      JPEG, PNG, WEBP or BMP · Single face only
                    </span>
                  </button>
                )}

                <input
                  ref={fileInputRef}
                  type="file"
                  accept="image/jpeg,image/png,image/webp,image/bmp"
                  className="hidden"
                  onChange={handleFileChange}
                />
              </div>

              <label className="flex flex-col gap-gutter-xs">
                <span className="font-label text-label-md text-dark-on-surface-variant">
                  Full Name
                </span>
                <input
                  type="text"
                  required
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  placeholder="Omkar Deshmukh"
                  className="w-full rounded-md bg-dark-surface-container-high border border-dark-outline-variant px-gutter-lg py-2.5 font-body text-body-md text-dark-on-surface placeholder:text-dark-outline focus:border-ice-blue focus:outline-none"
                />
              </label>

              <div className="grid grid-cols-2 gap-gutter-sm">
                <label className="flex flex-col gap-gutter-xs">
                  <span className="font-label text-label-md text-dark-on-surface-variant">
                    Email
                  </span>
                  <input
                    type="email"
                    required
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    placeholder="you@example.com"
                    className="w-full rounded-md bg-dark-surface-container-high border border-dark-outline-variant px-gutter-md py-2.5 font-body text-body-md text-dark-on-surface placeholder:text-dark-outline focus:border-ice-blue focus:outline-none"
                  />
                </label>

                <label className="flex flex-col gap-gutter-xs">
                  <span className="font-label text-label-md text-dark-on-surface-variant">
                    Phone Number
                  </span>
                  <input
                    type="tel"
                    required
                    value={phoneNumber}
                    onChange={(e) => setPhoneNumber(e.target.value)}
                    placeholder="9876543210"
                    className="w-full rounded-md bg-dark-surface-container-high border border-dark-outline-variant px-gutter-md py-2.5 font-body text-body-md text-dark-on-surface placeholder:text-dark-outline focus:border-ice-blue focus:outline-none"
                  />
                </label>
              </div>

              <div className="grid grid-cols-3 gap-gutter-sm">
                <label className="col-span-2 flex flex-col gap-gutter-xs">
                  <div className="flex items-center justify-between">
                    <span className="font-label text-label-md text-dark-on-surface-variant">
                      Password (8+ chars)
                    </span>
                    <button
                      type="button"
                      onClick={() => setShowRegPw((s) => !s)}
                      className="font-label text-label-sm text-ice-blue"
                    >
                      {showRegPw ? 'Hide' : 'Show'}
                    </button>
                  </div>
                  <input
                    type={showRegPw ? 'text' : 'password'}
                    required
                    minLength={8}
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder="••••••••"
                    className="w-full rounded-md bg-dark-surface-container-high border border-dark-outline-variant px-gutter-md py-2.5 font-body text-body-md text-dark-on-surface placeholder:text-dark-outline focus:border-ice-blue focus:outline-none"
                  />
                </label>

                <label className="flex flex-col gap-gutter-xs">
                  <span className="font-label text-label-md text-dark-on-surface-variant">
                    4-Digit PIN
                  </span>
                  <input
                    type="password"
                    inputMode="numeric"
                    required
                    maxLength={4}
                    value={pin}
                    onChange={(e) => setPin(e.target.value.replace(/\D/g, '').slice(0, 4))}
                    placeholder="••••"
                    className="w-full rounded-md bg-dark-surface-container-high border border-dark-outline-variant px-gutter-md py-2.5 text-center font-mono text-title-md tracking-widest text-dark-on-surface placeholder:text-dark-outline focus:border-ice-blue focus:outline-none"
                  />
                </label>
              </div>

              <label className="flex items-start gap-gutter-sm rounded-md bg-dark-surface-container-high border border-dark-outline-variant p-gutter-md cursor-pointer">
                <input
                  type="checkbox"
                  checked={consentGiven}
                  onChange={(e) => setConsentGiven(e.target.checked)}
                  className="mt-0.5 h-4 w-4 rounded border-dark-outline bg-dark-surface-container text-google-blue focus:ring-ice-blue"
                />
                <span className="font-body text-label-md text-dark-on-surface-variant leading-snug">
                  I explicitly consent to encrypted 512-D facial template storage in the universal Face-to-Pay registry so verified users can pay me.
                </span>
              </label>

              {error && (
                <div className="rounded-md bg-dark-on-error/70 border border-dark-error/40 px-gutter-md py-gutter-sm font-label text-label-md text-dark-error">
                  {error}
                </div>
              )}

              <button
                type="submit"
                disabled={submitting}
                className="w-full inline-flex items-center justify-center gap-gutter-sm rounded-full bg-google-blue text-on-google-blue px-6 py-4 text-label-lg font-label hover:opacity-90 active:scale-[0.98] disabled:opacity-50 transition-opacity duration-state-change"
              >
                <span className="material-symbols-outlined text-title-lg" aria-hidden="true">
                  verified_user
                </span>
                <span>{submitting ? 'Encrypting & Registering…' : 'Create Account & Enroll Face'}</span>
              </button>
            </form>
          )}
        </main>

        <footer className="text-center font-label text-label-sm text-dark-on-surface-variant pb-gutter-xs">
          AES-256 Encrypted Biometrics · Bcrypt Credentials · Atomic Ledger
        </footer>
      </div>
    </div>
  );
}
