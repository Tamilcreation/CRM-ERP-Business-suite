# Platform Restyle R3a QA (Pattern Audit, Login/Register, Dashboard, Organizations & Branches, Profile & Sessions)

Date: 2026-12-12
Scope: Chromium `v`-mode regex `pattern` audit (`#sourceCode`, `#roleSlug`, `#orgSlug`), `docs/PROJECT_STATUS.md` refresh, and Phase R3a restyle (`app/(auth)/layout.tsx`, `/login`, `/dashboard`, `/settings/organizations`, `/settings/profile`). No backend, migration, RLS, API, authentication, or authorization behavior changes.

## Automated & Local Checks
- `npm run lint` (`eslint .`) -> clean pass
- `npm run build` (`next build`) -> clean pass (`21` production routes built; `/dev/components` excluded)
- `npm run typecheck` (`tsc --noEmit`) -> clean pass
- `npm test` (`jest`) -> 18 suites / 81 tests passing (`75` prior + `2` pattern `v`-mode tests in `crm-settings.test.tsx`/`phase1-ui.test.tsx` + `1` R3a login error/mode-reset test in `login-errors.test.tsx` + `3` R3a tests in `platform-r3a.test.tsx` covering Dashboard loading/Retry, Organizations empty/Retry, and Profile session revoke `ConfirmDialog`)
- `/dev/components` production build gate verified live: `npx next start` `GET /dev/components` -> HTTP `404`

## Full Functional & Light Theme QA (Platform + 21-Step CRM)
Tested live in Chromium against FastAPI + PostgreSQL 16 + Redis + local SMTP capture:
- Auth UI (`registerAndLoginUi`: `PASS`): Register flow -> wrong password error alert banner -> Sign In UI redirect to `/dashboard`.
- Dashboard (`/dashboard`): 4 summary cards (`Authenticated User`, `Active Organization`, `Effective Permissions`, `Backend Readiness`) rendered cleanly with real session & `/health/ready` data.
- Organizations & Branches UI (`organizationsAndBranchesUi`: `PASS`): Create Organization & Branch, My Memberships & Branches cards, status Badges.
- Profile & Sessions UI (`profileAndSessionRevokeUi`: `PASS`): Multi-session view, `Current Session` teal Badge, `ConfirmDialog` `"Revoke current session"`, and `"Revoked"` status update.
- Chromium `v`-mode Pattern Audit (`crmSettingsPatternNoConsoleError`: `PASS`): Zero `Invalid character in character class` console errors on `/crm/settings` (`#sourceCode`) or `/settings/roles` (`#roleSlug`); `adminConsoleErrors` recorded only intentional negative-test HTTP `400`/`401`/`403`/`409` responses.
- Logout UI (`logoutUi`: `PASS`): Topbar `Sign Out` -> `/login`.
- Full 21-step CRM light flow (`Admin`, `Sales Rep`, `Read-Only`): `step1` through `step20` all `PASS` (`step18_salesRep`: `PASS`, `step19_readOnly`: `PASS`).

## Viewport Matrix (`scrollWidth <= innerWidth`, Sign Out visible, no clipped controls)
Tested on `/login`, `/login` (Register mode), `/dashboard`, `/settings/organizations`, and `/settings/profile`:
- Light theme (`1920 px`, `1440 px`, `1280 px`, `390 px`): `0 px` horizontal overflow (`docWidth === innerWidth`) and `signOutVisible: true` across all `20` captures (`light-*.png`). Note: unauthenticated `/login` and `/register` before setting explicit theme preference report `themeAttr: "system"` (`isDark: false`); authenticated `/dashboard`, `/settings/organizations`, and `/settings/profile` report `themeAttr: "light"`.
- Dark theme (`1280 px` & `390 px`): `0 px` horizontal overflow and `signOutVisible: true` across all `10` route captures plus `dark-profile-confirm-1280.png` (`31` total PNGs in this directory).

## Dark Theme Contrast & Glass Surface Audit (`1280 px` & `390 px`)
Measured from computed styles in dark mode (`data-theme="dark"`):
- Glass chrome: authenticated `.chrome-header` and `.chrome-sidebar` report `backdropFilter: "blur(12px)"`; `ConfirmDialog` uses `overlay-glass`.
- Opaque content surfaces: auth, dashboard, organization, branch, profile, and session card containers report `alpha === 1` and `backdropFilter: "none"`.
- Measured dark contrast ratios:
  - Authenticated pages (`dashboard`, `organizations`, `profile`): Page title `h1`/`h3` `17.49:1` (`rgb(241, 245, 249)` on `rgb(10, 15, 26)`), Body description `9.21:1` (`rgb(168, 181, 199)` on `rgb(10, 15, 26)`), Sidebar link `17.34:1`, Card text `16.51:1` (`rgb(241, 245, 249)` on `rgb(16, 22, 35)`), Primary button `5.46:1` (`rgb(15, 23, 41)` on `rgb(128, 130, 244)`), Dashboard healthy/active Badge `9.45:1` (`rgb(134, 233, 187)` on `rgb(15, 51, 38)`), Profile Input `15.02:1` (`16.51:1` on Organizations).
  - Unauthenticated pages (`login`, `register`): Card heading `16.51:1`, Body description `8.7:1`, Card & Input text `16.51:1`, `HttpOnly + CSRF` Badge `14.14:1` (`rgb(241, 245, 249)` on `rgb(29, 36, 53)`), Primary button `5.46:1` (`7:1` on `390 px` Register).
