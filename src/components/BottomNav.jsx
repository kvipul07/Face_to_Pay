export default function BottomNav({ activeTab, onSelectTab, onScanFace, showFab = true }) {
  return (
    <>
      {showFab && (
        <div className="fixed bottom-20 left-0 right-0 z-30 flex justify-center pointer-events-none">
          <button
            type="button"
            onClick={onScanFace}
            className="pointer-events-auto inline-flex items-center justify-center gap-gutter-sm rounded-full bg-google-blue text-on-google-blue px-gutter-xl py-3.5 shadow-lg transition-transform duration-state-change hover:opacity-95 active:scale-[0.98] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ice-blue"
          >
            <span className="material-symbols-outlined text-title-lg" aria-hidden="true">
              face
            </span>
            <span className="font-label text-label-lg">Scan Face</span>
          </button>
        </div>
      )}

      <nav
        aria-label="Primary navigation"
        className="fixed bottom-0 left-0 right-0 z-20 max-w-md mx-auto bg-dark-surface-container border-t border-dark-outline-variant px-gutter-sm py-gutter-sm grid grid-cols-4 items-center"
      >
        <NavItem
          icon="home"
          label="Home"
          active={activeTab === 'HOME'}
          onClick={() => onSelectTab('HOME')}
        />
        <NavItem
          icon="payments"
          label="Money"
          active={activeTab === 'MONEY'}
          onClick={() => onSelectTab('MONEY')}
        />
        <NavItem
          icon="shield"
          label="Privacy"
          badge="Safe"
          active={activeTab === 'PRIVACY'}
          onClick={() => onSelectTab('PRIVACY')}
        />
        <NavItem
          icon="person"
          label="You"
          active={activeTab === 'YOU'}
          onClick={() => onSelectTab('YOU')}
        />
      </nav>
    </>
  );
}

function NavItem({ icon, label, badge = null, active, onClick }) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-current={active ? 'page' : undefined}
      className={`relative flex flex-col items-center gap-1 py-1 transition-colors duration-state-change focus-visible:outline-none ${
        active ? 'text-dark-primary' : 'text-dark-on-surface-variant hover:text-dark-on-surface'
      }`}
    >
      <span
        className={`relative inline-flex items-center justify-center px-4 py-1 rounded-full transition-colors duration-state-change ${
          active ? 'bg-dark-secondary-container text-dark-on-secondary-container' : ''
        }`}
      >
        <span
          className="material-symbols-outlined text-title-lg"
          style={active ? { fontVariationSettings: "'FILL' 1" } : undefined}
          aria-hidden="true"
        >
          {icon}
        </span>
        {badge && (
          <span className="absolute -top-1 -right-1 rounded-full bg-success-container text-on-success-container px-1.5 py-0.5 font-label text-label-sm leading-none">
            {badge}
          </span>
        )}
      </span>
      <span
        className={`font-label text-label-md ${
          active ? 'text-dark-on-surface' : ''
        }`}
      >
        {label}
      </span>
    </button>
  );
}
