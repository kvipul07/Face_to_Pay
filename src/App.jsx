/**
 * App – Face-to-Pay Web Application (Single-Session Auth + Mandatory Live Capture)
 */
import { useCallback, useEffect, useState } from 'react';
import BottomNav from './components/BottomNav';
import AuthScreen from './screens/AuthScreen';
import HomeScreen from './screens/HomeScreen';
import ScannerScreen from './screens/ScannerScreen';
import CandidateConfirmationScreen from './screens/CandidateConfirmationScreen';
import AuthorizePayModal from './screens/AuthorizePayModal';
import ReceiptScreen from './screens/ReceiptScreen';
import MoneyScreen from './screens/MoneyScreen';
import PrivacyScreen from './screens/PrivacyScreen';
import ProfileScreen from './screens/ProfileScreen';
import AddMoneyModal from './screens/AddMoneyModal';
import {
  clearStoredToken,
  getMe,
  getMyWalletSummary,
  getStoredToken,
  logoutUser,
} from './services/api';

const TABS = {
  HOME: 'HOME',
  MONEY: 'MONEY',
  PRIVACY: 'PRIVACY',
  YOU: 'YOU',
};

const FLOWS = {
  NONE: 'NONE',
  SCAN: 'SCAN',
  CONFIRM: 'CONFIRM',
  AUTHORIZE: 'AUTHORIZE',
  RECEIPT: 'RECEIPT',
};

export default function App() {
  const [booting, setBooting] = useState(true);
  const [currentUser, setCurrentUser] = useState(null);
  const [fundingMethods, setFundingMethods] = useState([]);
  const [summary, setSummary] = useState(null);
  const [loadingSummary, setLoadingSummary] = useState(false);

  const [tab, setTab] = useState(TABS.HOME);
  const [flow, setFlow] = useState(FLOWS.NONE);
  const [candidate, setCandidate] = useState(null);
  const [receipt, setReceipt] = useState(null);
  const [showAddMoney, setShowAddMoney] = useState(false);
  const [pinUnlocked, setPinUnlocked] = useState(false);
  const [apiError, setApiError] = useState(null);

  const refreshAccountData = useCallback(async () => {
    if (!getStoredToken()) {
      setCurrentUser(null);
      setSummary(null);
      setFundingMethods([]);
      setBooting(false);
      return;
    }

    setLoadingSummary(true);
    try {
      setApiError(null);
      const data = await getMyWalletSummary();
      setCurrentUser(data.user);
      setFundingMethods(data.funding_methods || []);
      setSummary(data);
    } catch (err) {
      if (err.status === 401) {
        clearStoredToken();
        setCurrentUser(null);
        setSummary(null);
        setFundingMethods([]);
        setPinUnlocked(false);
      } else {
        // Fallback to /auth/me if summary failed transiently
        try {
          const me = await getMe();
          setCurrentUser(me);
        } catch {
          setApiError(err.message || 'Could not reach Face-to-Pay server.');
        }
      }
    } finally {
      setLoadingSummary(false);
      setBooting(false);
    }
  }, []);

  useEffect(() => {
    refreshAccountData();
  }, [refreshAccountData]);

  const handleAuthenticated = useCallback(
    async (session) => {
      setCurrentUser(session.user);
      setFundingMethods(session.funding_methods || []);
      setPinUnlocked(false);
      setTab(TABS.HOME);
      setFlow(FLOWS.NONE);
      setCandidate(null);
      setReceipt(null);
      await refreshAccountData();
    },
    [refreshAccountData],
  );

  const handleSignOut = useCallback(async () => {
    await logoutUser();
    setCurrentUser(null);
    setSummary(null);
    setFundingMethods([]);
    setPinUnlocked(false);
    setTab(TABS.HOME);
    setFlow(FLOWS.NONE);
    setCandidate(null);
    setReceipt(null);
    setShowAddMoney(false);
  }, []);

  const resetFlow = useCallback(() => {
    setCandidate(null);
    setReceipt(null);
    setFlow(FLOWS.NONE);
  }, []);

  const handleMatchFound = useCallback((profile) => {
    setCandidate(profile);
    setFlow(FLOWS.CONFIRM);
  }, []);

  const handlePaymentSuccess = useCallback(
    async (receiptData) => {
      setReceipt(receiptData);
      setFlow(FLOWS.RECEIPT);
      await refreshAccountData();
    },
    [refreshAccountData],
  );

  if (booting) {
    return (
      <div className="min-h-screen w-full bg-dark-background flex items-center justify-center">
        <div className="w-10 h-10 rounded-full border-2 border-dark-outline-variant border-t-ice-blue animate-spin" />
      </div>
    );
  }

  // Protected Auth Gate
  if (!currentUser) {
    return <AuthScreen onAuthenticated={handleAuthenticated} />;
  }

  // Full-screen Payment Flows
  if (flow === FLOWS.SCAN) {
    return (
      <div className="min-h-screen w-full bg-dark-background">
        <ScannerScreen onMatchFound={handleMatchFound} onBack={resetFlow} />
      </div>
    );
  }

  if (flow === FLOWS.CONFIRM && candidate) {
    return (
      <div className="min-h-screen w-full bg-dark-background">
        <CandidateConfirmationScreen
          candidate={candidate}
          onConfirm={() => setFlow(FLOWS.AUTHORIZE)}
          onReject={() => setFlow(FLOWS.SCAN)}
        />
      </div>
    );
  }

  if (flow === FLOWS.AUTHORIZE && candidate) {
    return (
      <div className="min-h-screen w-full bg-dark-background">
        <AuthorizePayModal
          payer={currentUser}
          candidate={candidate}
          onSuccess={handlePaymentSuccess}
          onCancel={() => setFlow(FLOWS.CONFIRM)}
          onRescanNeeded={() => {
            setCandidate(null);
            setFlow(FLOWS.SCAN);
          }}
          onNeedFunds={() => {
            resetFlow();
            setShowAddMoney(true);
          }}
        />
      </div>
    );
  }

  if (flow === FLOWS.RECEIPT && receipt) {
    return (
      <div className="min-h-screen w-full bg-dark-background">
        <ReceiptScreen
          receipt={receipt}
          onDone={() => {
            resetFlow();
            setTab(TABS.HOME);
          }}
        />
      </div>
    );
  }

  // Main 4-Tab Authenticated Shell
  return (
    <div className="min-h-screen w-full bg-dark-background text-dark-on-background">
      <div className="min-h-screen max-w-md mx-auto bg-dark-background flex flex-col relative">
        {apiError && (
          <div className="mx-page-margin mt-gutter-md rounded-md border border-dark-error/40 bg-dark-on-error/70 px-gutter-md py-gutter-sm text-label-md text-dark-error flex items-center justify-between gap-gutter-sm">
            <span>{apiError}</span>
            <button
              type="button"
              onClick={refreshAccountData}
              className="shrink-0 rounded-full bg-dark-error text-dark-on-error px-gutter-md py-1 font-label text-label-sm"
            >
              Retry
            </button>
          </div>
        )}

        {tab === TABS.HOME && (
          <HomeScreen
            currentUser={currentUser}
            onScanFace={() => setFlow(FLOWS.SCAN)}
            onAddMoney={() => setShowAddMoney(true)}
            onOpenMoney={() => setTab(TABS.MONEY)}
            onOpenPrivacy={() => setTab(TABS.PRIVACY)}
            onOpenYou={() => setTab(TABS.YOU)}
          />
        )}

        {tab === TABS.MONEY && (
          <MoneyScreen
            currentUser={currentUser}
            fundingMethods={fundingMethods}
            summary={summary}
            loadingSummary={loadingSummary}
            pinUnlocked={pinUnlocked}
            onPinUnlocked={() => setPinUnlocked(true)}
            onOpenAddMoney={() => setShowAddMoney(true)}
            onDataChanged={refreshAccountData}
          />
        )}

        {tab === TABS.PRIVACY && (
          <PrivacyScreen
            currentUser={currentUser}
            summary={summary}
            loadingSummary={loadingSummary}
            onConsentRevoked={handleSignOut}
          />
        )}

        {tab === TABS.YOU && (
          <ProfileScreen
            currentUser={currentUser}
            fundingMethods={fundingMethods}
            onOpenAddMoney={() => setShowAddMoney(true)}
            onOpenMoney={() => setTab(TABS.MONEY)}
            onOpenPrivacy={() => setTab(TABS.PRIVACY)}
            onSignOut={handleSignOut}
          />
        )}

        <BottomNav
          activeTab={tab}
          onSelectTab={setTab}
          onScanFace={() => setFlow(FLOWS.SCAN)}
          showFab={tab === TABS.HOME}
        />

        {showAddMoney && (
          <AddMoneyModal
            fundingMethods={fundingMethods}
            onClose={() => setShowAddMoney(false)}
            onSuccess={refreshAccountData}
          />
        )}
      </div>
    </div>
  );
}
