/**
 * AddMoneyModal
 *
 * Multi-method wallet top-up & account linking flow:
 *   - UPI ID (user@upi)
 *   - Debit / Credit Card (Card Number, Expiry, CVV)
 *   - Net Banking / Bank Account Transfer (Bank Name, Account Number, IFSC)
 * Returns an instant top-up receipt on completion.
 */
import { useState } from 'react';
import { v4 as uuidv4 } from 'uuid';
import { addFunds, formatCurrency, formatTimestamp } from '../services/api';

const PRESET_AMOUNTS = ['500', '1000', '2500', '5000'];

export default function AddMoneyModal({
  fundingMethods = [],
  initialLinkOnly = false,
  onClose,
  onSuccess,
}) {
  const [selectedSavedId, setSelectedSavedId] = useState(
    !initialLinkOnly && fundingMethods.length > 0 ? fundingMethods[0].method_id : 'new',
  );
  const [methodType, setMethodType] = useState('upi');
  const [amount, setAmount] = useState('1000');

  // UPI
  const [upiId, setUpiId] = useState('');
  // Card
  const [cardNumber, setCardNumber] = useState('');
  const [expiry, setExpiry] = useState('');
  const [cvv, setCvv] = useState('');
  const [cardHolder, setCardHolder] = useState('');
  // Net Banking
  const [bankName, setBankName] = useState('');
  const [accountNumber, setAccountNumber] = useState('');
  const [ifscCode, setIfscCode] = useState('');

  const [saveMethod, setSaveMethod] = useState(true);
  const [idempotencyKey, setIdempotencyKey] = useState(() => uuidv4());
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState(null);
  const [receipt, setReceipt] = useState(null);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError(null);

    const numAmt = Number(amount);
    if (!numAmt || numAmt <= 0 || numAmt > 100000) {
      setError('Enter an amount between ₹1 and ₹1,00,000.');
      return;
    }

    const payload = {
      amount: numAmt.toFixed(2),
      idempotency_key: idempotencyKey,
      save_method: saveMethod,
    };

    if (selectedSavedId !== 'new') {
      payload.funding_method_id = selectedSavedId;
    } else {
      payload.method_type = methodType;
      if (methodType === 'upi') {
        payload.upi_id = upiId.trim();
      } else if (methodType === 'card') {
        payload.card_number = cardNumber.replace(/\D/g, '');
        payload.expiry = expiry.trim();
        payload.cvv = cvv.replace(/\D/g, '');
        payload.card_holder = cardHolder.trim() || undefined;
      } else {
        payload.bank_name = bankName.trim() || undefined;
        payload.account_number = accountNumber.replace(/\s+/g, '');
        payload.ifsc_code = ifscCode.trim().toUpperCase();
      }
    }

    try {
      setSubmitting(true);
      const res = await addFunds(payload);
      setReceipt(res);
      await onSuccess(res);
    } catch (err) {
      setError(err.message || 'Could not add funds.');
      setIdempotencyKey(uuidv4());
    } finally {
      setSubmitting(false);
    }
  };

  if (receipt) {
    return (
      <div className="fixed inset-0 z-50 bg-dark-background/95 flex items-center justify-center px-page-margin animate-fade-in">
        <div className="w-full max-w-md rounded-xl bg-dark-surface-container border border-dark-outline-variant p-section flex flex-col items-center text-center gap-gutter-lg animate-slide-up">
          <div className="w-16 h-16 rounded-full bg-success-container text-success flex items-center justify-center border border-success/40">
            <span
              className="material-symbols-outlined text-[36px]"
              style={{ fontVariationSettings: "'FILL' 1" }}
              aria-hidden="true"
            >
              check_circle
            </span>
          </div>

          <div>
            <p className="font-label text-label-md text-success">Funds Credited</p>
            <p className="font-display text-display-lg-mobile text-dark-on-surface tabular-nums mt-1">
              +{formatCurrency(receipt.amount)}
            </p>
          </div>

          <div className="w-full rounded-lg bg-dark-surface-container-high border border-dark-outline-variant p-gutter-lg text-left space-y-gutter-sm">
            <div className="flex justify-between gap-2">
              <span className="font-label text-label-md text-dark-on-surface-variant">Source</span>
              <span className="font-label text-label-md text-dark-on-surface">
                {receipt.method_label}
              </span>
            </div>
            <div className="flex justify-between gap-2">
              <span className="font-label text-label-md text-dark-on-surface-variant">
                New Wallet Balance
              </span>
              <span className="font-title text-title-md text-success tabular-nums">
                {formatCurrency(receipt.balance_after)}
              </span>
            </div>
            <div className="flex justify-between gap-2">
              <span className="font-label text-label-md text-dark-on-surface-variant">
                Transaction ID
              </span>
              <span className="font-mono text-label-md text-dark-on-surface">
                {receipt.txn_ref}
              </span>
            </div>
            <div className="flex justify-between gap-2">
              <span className="font-label text-label-md text-dark-on-surface-variant">Time</span>
              <span className="font-label text-label-sm text-dark-on-surface-variant">
                {formatTimestamp(receipt.created_at)}
              </span>
            </div>
          </div>

          <button
            type="button"
            onClick={onClose}
            className="w-full rounded-full bg-google-blue text-on-google-blue py-3.5 font-label text-label-lg hover:opacity-90"
          >
            Done
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="fixed inset-0 z-50 bg-black/75 backdrop-blur-sm flex items-end sm:items-center justify-center animate-fade-in">
      <div className="w-full max-w-md max-h-[92vh] overflow-y-auto rounded-t-xl sm:rounded-xl bg-dark-surface-container border border-dark-outline-variant p-gutter-xl flex flex-col gap-gutter-lg animate-slide-up">
        <div className="flex items-center justify-between">
          <div>
            <h2 className="font-title text-title-lg text-dark-on-surface">
              Add Money to Wallet
            </h2>
            <p className="font-body text-body-md text-dark-on-surface-variant">
              Instant simulated credit via UPI, Card, or Net Banking
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close"
            className="w-9 h-9 rounded-full bg-dark-surface-container-high text-dark-on-surface flex items-center justify-center hover:bg-dark-surface-container-highest"
          >
            <span className="material-symbols-outlined text-title-lg">close</span>
          </button>
        </div>

        <form onSubmit={handleSubmit} className="flex flex-col gap-gutter-lg">
          {/* Amount */}
          <div className="flex flex-col items-center gap-gutter-sm">
            <div className="inline-flex items-baseline gap-gutter-xs">
              <span className="font-display text-display-lg-mobile text-dark-on-surface">₹</span>
              <input
                type="text"
                inputMode="decimal"
                value={amount}
                onChange={(e) => {
                  setAmount(e.target.value.replace(/[^0-9.]/g, ''));
                  setIdempotencyKey(uuidv4());
                }}
                aria-label="Top-up amount"
                className="w-32 bg-transparent border-0 border-b-2 border-dark-outline-variant pb-1 text-center font-display text-display-lg-mobile text-dark-on-surface tabular-nums focus:border-ice-blue focus:outline-none"
              />
            </div>

            <div className="flex flex-wrap justify-center gap-gutter-xs">
              {PRESET_AMOUNTS.map((p) => (
                <button
                  key={p}
                  type="button"
                  onClick={() => {
                    setAmount(p);
                    setIdempotencyKey(uuidv4());
                  }}
                  className={`rounded-full px-gutter-md py-1 font-label text-label-md border ${
                    amount === p
                      ? 'bg-dark-secondary-container text-dark-on-secondary-container border-ice-blue/40'
                      : 'bg-dark-surface-container-high text-dark-on-surface-variant border-dark-outline-variant'
                  }`}
                >
                  +₹{p}
                </button>
              ))}
            </div>
          </div>

          {/* Saved Funding Methods */}
          {fundingMethods.length > 0 && (
            <div className="flex flex-col gap-gutter-xs">
              <span className="font-label text-label-md text-dark-on-surface-variant">
                Saved Funding Methods
              </span>
              <div className="flex flex-col gap-gutter-xs">
                {fundingMethods.map((m) => (
                  <button
                    key={m.method_id}
                    type="button"
                    onClick={() => setSelectedSavedId(m.method_id)}
                    className={`w-full rounded-md border px-gutter-md py-2.5 flex items-center justify-between text-left ${
                      selectedSavedId === m.method_id
                        ? 'bg-dark-surface-container-high border-ice-blue'
                        : 'bg-dark-surface-container-low border-dark-outline-variant'
                    }`}
                  >
                    <div className="flex items-center gap-gutter-sm">
                      <span className="material-symbols-outlined text-ice-blue text-title-md">
                        {m.method_type === 'upi'
                          ? 'qr_code_2'
                          : m.method_type === 'card'
                            ? 'credit_card'
                            : 'account_balance'}
                      </span>
                      <div>
                        <p className="font-label text-label-lg text-dark-on-surface">{m.label}</p>
                        <p className="font-label text-label-sm text-dark-on-surface-variant uppercase">
                          {m.method_type}
                        </p>
                      </div>
                    </div>
                    <span className="material-symbols-outlined text-ice-blue text-title-md">
                      {selectedSavedId === m.method_id
                        ? 'radio_button_checked'
                        : 'radio_button_unchecked'}
                    </span>
                  </button>
                ))}

                <button
                  type="button"
                  onClick={() => setSelectedSavedId('new')}
                  className={`w-full rounded-md border px-gutter-md py-2.5 flex items-center gap-gutter-sm text-left ${
                    selectedSavedId === 'new'
                      ? 'bg-dark-surface-container-high border-ice-blue text-ice-blue'
                      : 'bg-dark-surface-container-low border-dark-outline-variant text-dark-on-surface-variant'
                  }`}
                >
                  <span className="material-symbols-outlined text-title-md">add_circle</span>
                  <span className="font-label text-label-lg">Use a new payment method</span>
                </button>
              </div>
            </div>
          )}

          {/* New Payment Method Inputs */}
          {selectedSavedId === 'new' && (
            <div className="flex flex-col gap-gutter-md">
              <div className="grid grid-cols-3 gap-gutter-xs rounded-full bg-dark-surface-container-high border border-dark-outline-variant p-1">
                {[
                  { id: 'upi', label: 'UPI ID' },
                  { id: 'card', label: 'Card' },
                  { id: 'netbanking', label: 'Net Banking' },
                ].map((opt) => (
                  <button
                    key={opt.id}
                    type="button"
                    onClick={() => setMethodType(opt.id)}
                    className={`rounded-full py-1.5 font-label text-label-md transition-colors ${
                      methodType === opt.id
                        ? 'bg-google-blue text-on-google-blue'
                        : 'text-dark-on-surface-variant hover:text-dark-on-surface'
                    }`}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>

              {methodType === 'upi' && (
                <label className="flex flex-col gap-gutter-xs">
                  <span className="font-label text-label-md text-dark-on-surface-variant">
                    UPI ID
                  </span>
                  <input
                    type="text"
                    required
                    value={upiId}
                    onChange={(e) => setUpiId(e.target.value)}
                    placeholder="user@okaxis"
                    className="w-full rounded-md bg-dark-surface-container-high border border-dark-outline-variant px-gutter-lg py-2.5 font-body text-body-md text-dark-on-surface placeholder:text-dark-outline focus:border-ice-blue focus:outline-none"
                  />
                </label>
              )}

              {methodType === 'card' && (
                <div className="flex flex-col gap-gutter-sm">
                  <label className="flex flex-col gap-gutter-xs">
                    <span className="font-label text-label-md text-dark-on-surface-variant">
                      Debit / Credit Card Number
                    </span>
                    <input
                      type="text"
                      inputMode="numeric"
                      required
                      maxLength={19}
                      value={cardNumber}
                      onChange={(e) => setCardNumber(e.target.value.replace(/[^\d\s]/g, ''))}
                      placeholder="4111 1111 1111 4242"
                      className="w-full rounded-md bg-dark-surface-container-high border border-dark-outline-variant px-gutter-lg py-2.5 font-mono text-body-md text-dark-on-surface placeholder:text-dark-outline focus:border-ice-blue focus:outline-none"
                    />
                  </label>
                  <div className="grid grid-cols-2 gap-gutter-sm">
                    <label className="flex flex-col gap-gutter-xs">
                      <span className="font-label text-label-md text-dark-on-surface-variant">
                        Expiry (MM/YY)
                      </span>
                      <input
                        type="text"
                        required
                        maxLength={5}
                        value={expiry}
                        onChange={(e) => setExpiry(e.target.value)}
                        placeholder="12/28"
                        className="w-full rounded-md bg-dark-surface-container-high border border-dark-outline-variant px-gutter-md py-2.5 font-mono text-body-md text-dark-on-surface placeholder:text-dark-outline focus:border-ice-blue focus:outline-none"
                      />
                    </label>
                    <label className="flex flex-col gap-gutter-xs">
                      <span className="font-label text-label-md text-dark-on-surface-variant">
                        CVV
                      </span>
                      <input
                        type="password"
                        inputMode="numeric"
                        required
                        maxLength={4}
                        value={cvv}
                        onChange={(e) => setCvv(e.target.value.replace(/\D/g, '').slice(0, 4))}
                        placeholder="123"
                        className="w-full rounded-md bg-dark-surface-container-high border border-dark-outline-variant px-gutter-md py-2.5 font-mono text-body-md text-dark-on-surface placeholder:text-dark-outline focus:border-ice-blue focus:outline-none"
                      />
                    </label>
                  </div>
                  <label className="flex flex-col gap-gutter-xs">
                    <span className="font-label text-label-md text-dark-on-surface-variant">
                      Cardholder Name (Optional)
                    </span>
                    <input
                      type="text"
                      value={cardHolder}
                      onChange={(e) => setCardHolder(e.target.value)}
                      placeholder="Name on card"
                      className="w-full rounded-md bg-dark-surface-container-high border border-dark-outline-variant px-gutter-lg py-2.5 font-body text-body-md text-dark-on-surface placeholder:text-dark-outline focus:border-ice-blue focus:outline-none"
                    />
                  </label>
                </div>
              )}

              {methodType === 'netbanking' && (
                <div className="flex flex-col gap-gutter-sm">
                  <label className="flex flex-col gap-gutter-xs">
                    <span className="font-label text-label-md text-dark-on-surface-variant">
                      Bank Name
                    </span>
                    <input
                      type="text"
                      value={bankName}
                      onChange={(e) => setBankName(e.target.value)}
                      placeholder="HDFC Bank"
                      className="w-full rounded-md bg-dark-surface-container-high border border-dark-outline-variant px-gutter-lg py-2.5 font-body text-body-md text-dark-on-surface placeholder:text-dark-outline focus:border-ice-blue focus:outline-none"
                    />
                  </label>
                  <label className="flex flex-col gap-gutter-xs">
                    <span className="font-label text-label-md text-dark-on-surface-variant">
                      Bank Account Number
                    </span>
                    <input
                      type="text"
                      inputMode="numeric"
                      required
                      value={accountNumber}
                      onChange={(e) => setAccountNumber(e.target.value.replace(/\D/g, ''))}
                      placeholder="123456789012"
                      className="w-full rounded-md bg-dark-surface-container-high border border-dark-outline-variant px-gutter-lg py-2.5 font-mono text-body-md text-dark-on-surface placeholder:text-dark-outline focus:border-ice-blue focus:outline-none"
                    />
                  </label>
                  <label className="flex flex-col gap-gutter-xs">
                    <span className="font-label text-label-md text-dark-on-surface-variant">
                      IFSC Code
                    </span>
                    <input
                      type="text"
                      required
                      maxLength={11}
                      value={ifscCode}
                      onChange={(e) => setIfscCode(e.target.value.toUpperCase())}
                      placeholder="HDFC0001234"
                      className="w-full rounded-md bg-dark-surface-container-high border border-dark-outline-variant px-gutter-lg py-2.5 font-mono text-body-md text-dark-on-surface placeholder:text-dark-outline focus:border-ice-blue focus:outline-none"
                    />
                  </label>
                </div>
              )}

              <label className="flex items-center gap-gutter-sm cursor-pointer">
                <input
                  type="checkbox"
                  checked={saveMethod}
                  onChange={(e) => setSaveMethod(e.target.checked)}
                  className="h-4 w-4 rounded border-dark-outline bg-dark-surface-container text-google-blue"
                />
                <span className="font-body text-label-md text-dark-on-surface-variant">
                  Save and link this payment method for future top-ups
                </span>
              </label>
            </div>
          )}

          {error && (
            <div className="rounded-md bg-dark-on-error/70 border border-dark-error/40 px-gutter-md py-gutter-sm font-label text-label-md text-dark-error">
              {error}
            </div>
          )}

          <button
            type="submit"
            disabled={submitting}
            className="w-full inline-flex items-center justify-center gap-gutter-sm rounded-full bg-google-blue text-on-google-blue px-6 py-4 text-label-lg font-label hover:opacity-90 disabled:opacity-50"
          >
            <span className="material-symbols-outlined text-title-lg">account_balance_wallet</span>
            <span className="tabular-nums">
              {submitting ? 'Adding Funds…' : `Add ${formatCurrency(Number(amount || 0))}`}
            </span>
          </button>
        </form>
      </div>
    </div>
  );
}
