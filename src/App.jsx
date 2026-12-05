/**
 * App – Face-to-Pay Web Application
 *
 * Full end-to-end biometric payment workflow wired to FastAPI:
 *   - Top header with active payer wallet selector & live balance
 *   - Tab 1: Scan & Pay  (SCAN -> CONFIRM -> AUTHORIZE -> RECEIPT)
 *   - Tab 2: Enroll Face (Capture / upload face, consent, custom PIN)
 *   - Tab 3: Wallet & Security (Switch payer, unlock PIN, ledger, audit log, revoke)
 */
import { useCallback, useEffect, useMemo, useState } from 'react';
import ScannerScreen from './screens/ScannerScreen';
import CandidateConfirmationScreen from './screens/CandidateConfirmationScreen';
import AuthorizePayModal from './screens/AuthorizePayModal';
import ReceiptScreen from './screens/ReceiptScreen';
import EnrollScreen from './screens/EnrollScreen';
import WalletSecurityScreen from './screens/WalletSecurityScreen';
import { formatCurrency, listWallets } from './services/api';

const TABS = {
  PAY: 'PAY',
  ENROLL: 'ENROLL',
  WALLET: 'WALLET',
};

const PAY_STEPS = {
  SCAN: 'SCAN',
  CONFIRM: 'CONFIRM',
  AUTHORIZE: 'AUTHORIZE',
  RECEIPT: 'RECEIPT',
};

export default function App() {
  const [tab, setTab] = useState(TABS.PAY);
  const [payStep, setPayStep] = useState(PAY_STEPS.SCAN);
  const [candidate, setCandidate] = useState(null);
  const [receipt, setReceipt] = useState(null);

  const [wallets, setWallets] = useState([]);
  const [activePayerId, setActivePayerId] = useState(null);
  const [unlockedPayerIds, setUnlockedPayerIds] = useState([]);
  const [loadingWallets, setLoadingWallets] = useState(true);
  const [apiError, setApiError] = useState(null);

  const refreshWallets = useCallback(async (preferredId = null) => {
    try {
      setApiError(null);
      const data = await listWallets();
      const list = data.wallets || [];
      setWallets(list);

      setActivePayerId((prev) => {
        if (preferredId && list.some((w) => w.user_id === preferredId && w.wallet_status === 'active')) {
          return preferredId;
        }
        if (prev && list.some((w) => w.user_id === prev && w.wallet_status === 'active')) {
          return prev;
        }
        const firstActive = list.find((w) => w.wallet_status === 'active');
        return firstActive ? firstActive.user_id : list[0]?.user_id || null;
      });
    } catch (err) {
      setApiError(err.message || 'Could not reach Face-to-Pay backend API.');
    } finally {
      setLoadingWallets(false);
    }
  }, []);

  useEffect(() => {
    refreshWallets();
  }, [refreshWallets]);

  const activeWallets = useMemo(
    () => wallets.filter((w) => w.wallet_status === 'active' && w.consent_active),
    [wallets],
  );

  const activePayer = useMemo(
    () => wallets.find((w) => w.user_id === activePayerId) || null,
    [wallets, activePayerId],
  );

  const resetPayFlow = useCallback(() => {
    setCandidate(null);
    setReceipt(null);
    setPayStep(PAY_STEPS.SCAN);
  }, []);

  const handleMatchFound = useCallback((profile) => {
    setCandidate(profile);
    setPayStep(PAY_STEPS.CONFIRM);
  }, []);

  const handlePaymentSuccess = useCallback(
    async (receiptData) => {
      setReceipt(receiptData);
      setPayStep(PAY_STEPS.RECEIPT);
      await refreshWallets();
    },
    [refreshWallets],
  );

  const handleEnrolled = useCallback(
    async (enrolled) => {
      await refreshWallets(activePayerId || enrolled.user_id);
    },
    [refreshWallets, activePayerId],
  );

  const handlePayerUnlocked = useCallback((userId) => {
    setUnlockedPayerIds((prev) => (prev.includes(userId) ? prev : [...prev, userId]));
  }, []);

  return (
    <div className="min-h-screen w-full bg-gray-950 text-white px-4 py-6 flex flex-col items-center">
      <div className="w-full max-w-lg flex flex-col gap-5">
        {/* Top App Header */}
        <header className="rounded-3xl border border-white/10 bg-gray-900/90 px-5 py-4 shadow-xl backdrop-blur">
          <div className="flex items-center justify-between gap-3">
            <div className="flex items-center gap-3">
              <div className="flex h-10 w-10 items-center justify-center rounded-2xl bg-brand-600/20 ring-1 ring-brand-500/40">
                <span className="text-base font-extrabold text-brand-300">FP</span>
              </div>
              <div>
                <h1 className="text-base font-bold tracking-tight text-white">Face-to-Pay</h1>
                <p className="text-[11px] text-gray-400">
                  Biometric Liveness · Risk Engine · Atomic Ledger
                </p>
              </div>
            </div>

            {/* Active Payer Quick Pill */}
            {activePayer ? (
              <div className="text-right">
                <div className="flex items-center justify-end gap-1.5">
                  <span className="text-[11px] text-gray-400">Paying as</span>
                  <select
                    aria-label="Select active payer"
                    value={activePayerId || ''}
                    onChange={(e) => {
                      setActivePayerId(e.target.value);
                      resetPayFlow();
                    }}
                    className="rounded-lg border border-white/15 bg-gray-950 px-2 py-1 text-xs font-semibold text-white outline-none focus:border-brand-500"
                  >
                    {activeWallets.map((w) => (
                      <option key={w.user_id} value={w.user_id}>
                        {w.display_name} ({w.masked_id})
                      </option>
                    ))}
                  </select>
                </div>
                <p className="mt-1 text-xs font-bold text-emerald-400">
                  Balance: {formatCurrency(activePayer.demo_balance)}
                </p>
              </div>
            ) : (
              <span className="rounded-full bg-white/5 px-3 py-1 text-xs text-gray-400 border border-white/10">
                {loadingWallets ? 'Loading…' : 'No wallet yet'}
              </span>
            )}
          </div>

          {/* Primary Navigation Tabs */}
          <nav className="mt-4 grid grid-cols-3 gap-1.5 rounded-2xl bg-gray-950 p-1 border border-white/10">
            <TabButton
              active={tab === TABS.PAY}
              onClick={() => setTab(TABS.PAY)}
              label="Scan & Pay"
            />
            <TabButton
              active={tab === TABS.ENROLL}
              onClick={() => setTab(TABS.ENROLL)}
              label="Enroll Face"
            />
            <TabButton
              active={tab === TABS.WALLET}
              onClick={() => setTab(TABS.WALLET)}
              label="Wallet & Security"
            />
          </nav>
        </header>

        {apiError && (
          <div className="rounded-2xl border border-red-500/35 bg-red-500/10 px-4 py-3 text-xs text-red-200 flex items-center justify-between gap-3">
            <span>{apiError}</span>
            <button
              type="button"
              onClick={() => refreshWallets()}
              className="rounded-lg bg-red-500/20 px-2.5 py-1 font-semibold hover:bg-red-500/30"
            >
              Retry
            </button>
          </div>
        )}

        {/* Main Content */}
        <main className="pb-6">
          {tab === TABS.PAY && (
            <>
              {payStep === PAY_STEPS.SCAN && (
                <ScannerScreen
                  activePayer={activePayer}
                  walletCount={activeWallets.length}
                  onMatchFound={handleMatchFound}
                  onGoEnroll={() => setTab(TABS.ENROLL)}
                />
              )}

              {payStep === PAY_STEPS.CONFIRM && candidate && (
                <CandidateConfirmationScreen
                  candidate={candidate}
                  onConfirm={() => setPayStep(PAY_STEPS.AUTHORIZE)}
                  onReject={resetPayFlow}
                />
              )}

              {payStep === PAY_STEPS.AUTHORIZE && candidate && (
                <>
                  <CandidateConfirmationScreen
                    candidate={candidate}
                    onConfirm={() => {}}
                    onReject={() => {}}
                  />
                  <AuthorizePayModal
                    payer={activePayer}
                    candidate={candidate}
                    onSuccess={handlePaymentSuccess}
                    onCancel={() => setPayStep(PAY_STEPS.CONFIRM)}
                    onRescanNeeded={resetPayFlow}
                  />
                </>
              )}

              {payStep === PAY_STEPS.RECEIPT && receipt && (
                <ReceiptScreen receipt={receipt} onDone={resetPayFlow} />
              )}
            </>
          )}

          {tab === TABS.ENROLL && (
            <EnrollScreen
              onEnrolled={handleEnrolled}
              onGoScan={() => {
                resetPayFlow();
                setTab(TABS.PAY);
              }}
            />
          )}

          {tab === TABS.WALLET && (
            <WalletSecurityScreen
              wallets={wallets}
              activePayerId={activePayerId}
              unlockedPayerIds={unlockedPayerIds}
              onSelectPayer={setActivePayerId}
              onPayerUnlocked={handlePayerUnlocked}
              onDataChanged={refreshWallets}
            />
          )}
        </main>
      </div>
    </div>
  );
}

function TabButton({ active, onClick, label }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`rounded-xl py-2 text-xs font-semibold transition ${
        active
          ? 'bg-brand-600 text-white shadow'
          : 'text-gray-400 hover:text-white hover:bg-white/5'
      }`}
    >
      {label}
    </button>
  );
}
