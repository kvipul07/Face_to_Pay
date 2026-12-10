import { useState } from 'react';

const TONE_PALETTES = [
  'bg-[#004A77] text-[#C2E7FF]',
  'bg-[#0F5223] text-[#C4EED0]',
  'bg-[#392C59] text-[#E9DDFF]',
  'bg-[#4A3200] text-[#FFDEA6]',
  'bg-[#1D3E6E] text-[#D3E3FD]',
  'bg-[#4F2631] text-[#FFD9E1]',
];

export function getInitials(name) {
  return (name || '?')
    .trim()
    .split(/\s+/)
    .filter(Boolean)
    .map((w) => w[0])
    .join('')
    .toUpperCase()
    .slice(0, 2);
}

function getToneClass(name) {
  const str = String(name || 'user');
  let hash = 0;
  for (let i = 0; i < str.length; i += 1) {
    hash = (hash * 31 + str.charCodeAt(i)) >>> 0;
  }
  return TONE_PALETTES[hash % TONE_PALETTES.length];
}

export default function Avatar({
  name,
  src = null,
  size = 'md',
  showDot = false,
  dotColor = 'bg-success',
  borderClass = 'border border-dark-outline-variant',
  className = '',
}) {
  const [imgFailed, setImgFailed] = useState(false);

  const sizeMap = {
    xs: 'w-7 h-7 text-[11px]',
    sm: 'w-10 h-10 text-label-md',
    md: 'w-14 h-14 text-title-md',
    lg: 'w-24 h-24 text-headline-lg-mobile',
  };

  const sizeClasses = sizeMap[size] || sizeMap.md;
  const toneClass = getToneClass(name);

  return (
    <div
      className={`relative rounded-full shrink-0 flex items-center justify-center font-headline font-semibold select-none ${sizeClasses} ${borderClass} ${
        src && !imgFailed ? 'bg-dark-surface-container-high overflow-hidden' : toneClass
      } ${className}`}
    >
      {src && !imgFailed ? (
        <img
          src={src}
          alt={name || 'User avatar'}
          onError={() => setImgFailed(true)}
          className="w-full h-full rounded-full object-cover"
        />
      ) : (
        <span>{getInitials(name)}</span>
      )}

      {showDot && (
        <span
          role="status"
          aria-label="Opted-In"
          className={`absolute -bottom-0.5 -right-0.5 w-3 h-3 rounded-full ${dotColor} border-2 border-dark-background`}
        />
      )}
    </div>
  );
}
