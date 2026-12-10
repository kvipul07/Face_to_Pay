---
name: "Face-to-Pay"
description: "Dark-mode Google Pay–inspired biometric payment design system with deep charcoal surfaces, Google Blue actions, and soft ice-blue accents."
---

## Overview

Face-to-Pay is a privacy-aware biometric mobile payment prototype modeled directly on Google Pay's dark-mode Material 3 visual language. The interface pairs a deep charcoal canvas (`#131314`) with elevated slate card surfaces (`#1E1F20`), decisive Google Blue (`#0B57D0`) primary actions, and soft ice-blue (`#A8C7FA`) accents.

The target audience is mobile-first digital payment users who value speed, clarity, and explicit biometric consent. Every surface, chip, and confirmation step communicates trust through calm tonal hierarchy, high-contrast status indicators, and restrained motion.

## Colors

The palette uses a dark-first Material 3 tonal architecture anchored by deep charcoal (`#131314`), elevated dark card surfaces (`#1E1F20`), and search/pill surfaces (`#282A2C`). Google Blue (`#0B57D0`) drives primary action tiles and buttons with crisp white labels, while Ice Blue (`#A8C7FA`) highlights secondary pill actions, active liveness guides, and selected navigation states.

- **Primary & Google Blue:** `#0B57D0` (`primary-container` / `google-blue`) for primary action buttons and quick-action tiles; `#A8C7FA` (`ice-blue` / `dark.primary`) for soft ice-blue accents and active indicators.
- **Surfaces:** `#131314` base canvas, `#1E1F20` elevated card surfaces, and `#282A2C` pill search bars and interactive chips.
- **Semantic Status:** Emerald green (`success`) is reserved strictly for consent verification, "Opted-In" presence dots, "Safe" privacy badges, and risk engine pass states.

```yaml
colors:
  google-blue: "#0B57D0"
  on-google-blue: "#FFFFFF"
  ice-blue: "#A8C7FA"
  on-ice-blue: "#062E6F"
  success: "#6DD58C"
  on-success: "#072711"
  success-container: "#0F5223"
  on-success-container: "#C4EED0"
  warning: "#FCD34D"
  on-warning: "#3B2500"
  light:
    primary: "#0B57D0"
    on-primary: "#FFFFFF"
    primary-container: "#D3E3FD"
    on-primary-container: "#041E49"
    secondary: "#4B5D8C"
    on-secondary: "#FFFFFF"
    background: "#F8F9FA"
    on-background: "#1F1F1F"
    surface: "#F8F9FA"
    surface-container-low: "#F1F3F4"
    surface-container: "#FFFFFF"
    surface-container-high: "#E8EAED"
    on-surface: "#1F1F1F"
    on-surface-variant: "#444746"
    outline: "#747775"
    outline-variant: "#C4C7C5"
    error: "#B3261E"
    on-error: "#FFFFFF"
  dark:
    primary: "#A8C7FA"
    on-primary: "#062E6F"
    primary-container: "#0B57D0"
    on-primary-container: "#FFFFFF"
    secondary: "#C2E7FF"
    on-secondary: "#003355"
    secondary-container: "#004A77"
    on-secondary-container: "#C2E7FF"
    background: "#131314"
    on-background: "#E3E3E3"
    surface: "#131314"
    surface-dim: "#0E0E0F"
    surface-container-low: "#1A1B1C"
    surface-container: "#1E1F20"
    surface-container-high: "#282A2C"
    surface-container-highest: "#333537"
    on-surface: "#E3E3E3"
    on-surface-variant: "#C4C7C5"
    outline: "#8E918F"
    outline-variant: "#444746"
    error: "#F2B8B5"
    on-error: "#601410"
```

## Typography

Geometric sans-serif **Plus Jakarta Sans** anchors all headlines, section titles, and currency figures, giving the interface Google Pay's approachable, modern geometric character. **Instrument Sans** handles body copy, status chips, and compact labels for crisp legibility on mobile viewports, while **Spline Sans Mono** renders masked payment handles and PIN dot indicators.

```yaml
typography:
  display-lg:
    fontFamily: "Plus Jakarta Sans"
    fontSize: 44px
    fontWeight: 600
    lineHeight: 52px
    letterSpacing: -0.5px
  display-lg-mobile:
    fontFamily: "Plus Jakarta Sans"
    fontSize: 32px
    fontWeight: 600
    lineHeight: 40px
    letterSpacing: -0.25px
  headline-lg:
    fontFamily: "Plus Jakarta Sans"
    fontSize: 28px
    fontWeight: 600
    lineHeight: 36px
    letterSpacing: -0.25px
  headline-lg-mobile:
    fontFamily: "Plus Jakarta Sans"
    fontSize: 22px
    fontWeight: 600
    lineHeight: 28px
    letterSpacing: -0.2px
  title-lg:
    fontFamily: "Plus Jakarta Sans"
    fontSize: 18px
    fontWeight: 600
    lineHeight: 24px
    letterSpacing: 0px
  title-md:
    fontFamily: "Plus Jakarta Sans"
    fontSize: 16px
    fontWeight: 500
    lineHeight: 22px
    letterSpacing: 0px
  body-lg:
    fontFamily: "Instrument Sans"
    fontSize: 16px
    fontWeight: 400
    lineHeight: 24px
    letterSpacing: 0px
  body-md:
    fontFamily: "Instrument Sans"
    fontSize: 14px
    fontWeight: 400
    lineHeight: 20px
    letterSpacing: 0.1px
  label-lg:
    fontFamily: "Plus Jakarta Sans"
    fontSize: 14px
    fontWeight: 600
    lineHeight: 20px
    letterSpacing: 0.1px
  label-md:
    fontFamily: "Instrument Sans"
    fontSize: 12px
    fontWeight: 500
    lineHeight: 16px
    letterSpacing: 0.2px
  label-sm:
    fontFamily: "Instrument Sans"
    fontSize: 11px
    fontWeight: 500
    lineHeight: 14px
    letterSpacing: 0.2px
  mono-md:
    fontFamily: "Spline Sans Mono"
    fontSize: 13px
    fontWeight: 500
    lineHeight: 18px
    letterSpacing: 0.2px
```

## Layout & Spacing

The layout uses a mobile-first **Fluid Grid** (`390px` base viewport) with `16px` horizontal page margins and a strict `4px` / `8px` spacing rhythm. Quick-action tiles and recipient avatars use symmetric 4-column grids (`12px` gutters), while section stacks maintain `20px–24px` vertical breathing room. Fixed bottom navigation and floating action pills reserve matching bottom scroll padding so content is never obscured.

```yaml
spacing:
  gutter-xs: 4px
  gutter-sm: 8px
  gutter-md: 12px
  gutter-lg: 16px
  gutter-xl: 20px
  section: 24px
  page-margin: 16px
```

## Elevation & Depth

Depth is achieved purely through **tonal surface stepping** rather than drop shadows or heavy borders: `#131314` base canvas → `#1E1F20` elevated cards → `#282A2C` interactive pills and search bars. Outlined secondary cards and action pills use crisp `1px` `outline-variant` (`#444746`) borders. Floating action pills (`Scan Face`) use subtle ambient elevation to separate cleanly from scrolling content beneath.

## Shapes

The shape language follows Material 3's friendly, tactile geometry: full-pill (`9999px`) capsules for search bars, primary CTAs, status chips, and avatars; `16px`–`24px` rounded rectangles for hero banners, quick-action tiles, and confirmation cards.

```yaml
rounded:
  sm: 8px
  DEFAULT: 12px
  md: 16px
  lg: 20px
  xl: 24px
  full: 9999px
```

## Motion & Micro-interaction

Motion is crisp, responsive, and restrained. Button presses and tile taps respond within `100ms`, while biometric scanner rings and confirmation card transitions decelerate smoothly over `250ms`. Only `transform`, `opacity`, and color properties animate.

```yaml
motion:
  state-change:
    duration: 100ms
    delay: 0ms
    timingFunction: ease-out
  surface-enter:
    duration: 250ms
    delay: 0ms
    timingFunction: cubic-bezier(0.2, 0, 0, 1)
  surface-exit:
    duration: 150ms
    delay: 0ms
    timingFunction: cubic-bezier(0.3, 0, 1, 1)
```

## Voice & Content Strategy

Copy is direct, reassuring, and privacy-first—matching Google Pay's plain-spoken utility.
- **Tone of voice:** Calm, trustworthy, and transparent about biometric consent and risk checks. Avoids hype or buzzwords.
- **Capitalisation:** Sentence case for notices, banners, and status chips; concise title-case or verb-first labels for primary buttons (`Enroll Face`, `Confirm Recipient`, `Authorize & Send ₹500`).
- **Numbers & identifiers:** Currency uses the Indian Rupee symbol (`₹`) with `tabular-nums`; recipient handles are masked (`omk***@facetopay`) until confirmation; match confidence is shown to one decimal place (`98.4% Match`).

## Components

Component implementations live as individual HTML sticker sheet files in
`components/`. Each file contains the canonical, styled HTML components with
`<!-- COMPONENT: name -->` comment markers. Read each file before use.

- **Avatar** → `@components/avatar.html` — `avatar-image`, `avatar-editable`
- **Badge** → `@components/badge.html` — `badge-numeric`, `badge-dot`
- **Button** → `@components/button.html` — `button-primary`, `button-icon`, `button-with-icon`
- **Card** → `@components/card.html` — `card-elevated`, `card-action`, `card-interactive`, `card-interactive-2`
- **Chip** → `@components/chip.html` — `chip-action`, `chip-input`, `chip-with-icon`
- **Input Field** → `@components/input-field.html` — `input-field-text`, `input-field-icon`
- **Searchbar** → `@components/searchbar.html` — `searchbar-standard`, `searchbar-with-suggestions`
- **Typography** → `@components/typography.html` — `typography-display`, `typography-body`, `typography-label`
