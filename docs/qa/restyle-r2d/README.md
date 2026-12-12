# CRM Restyle R2d QA (Pipelines Settings, Sources & Tags, `/dev/components`, Dashboard Copy)

Date: 2026-12-12
Scope: Phase R2d restyle (`/crm/settings/pipelines` and `/crm/settings`), dev-only route exclusion for `/dev/components`, neutral `/dashboard` overview description, and `docs.zip` `.gitignore` addition. No backend, migration, RLS, API, or permission logic changes.

## Automated & Local Checks
- `npm run lint` (`eslint .`) -> clean pass
- `npm run build` (`next build`) -> clean pass (`21` production routes built; `/dev/components` excluded)
- `npm run typecheck` (`tsc --noEmit`) -> clean pass
- `npm test` (`jest`) -> 17 suites / 75 tests passing (70 prior + 5 new R2d tests for Pipelines/Sources loading, empty, `ErrorState` `Retry`, `ConfirmDialog` deactivate/delete, and Sales Rep access denial)
- `/dev/components` build gate verified live:
  - `npx next start` (`NODE_ENV=production`) `GET /dev/components` -> HTTP `404`
  - `npx next dev` (`NODE_ENV=development`) `GET /dev/components` -> HTTP `200`
- `/dashboard` description verified live: renders `"Workspace overview, active organization, and platform readiness."` without stale Phase 1 wording.

## Full 21-Step Functional QA in Light Theme (Admin, Sales Rep, Read-Only)
Tested against live FastAPI + PostgreSQL 16 + Redis + local SMTP capture:
- Admin workflows:
  - Sidebar CRM navigation links (`PASS`)
  - Default pipeline inspection (`New`, `Qualified`, `Proposal`, `Negotiation`, `Closed Won`, `Closed Lost` badges & swatches) (`PASS`)
  - Pipeline create, duplicate conflict, Archive `ConfirmDialog` + default-pipeline `409` guard error display, stage create, and stage `ConfirmDialog` delete (`PASS`)
  - Sources & Tags create, Lead Source Deactivate `ConfirmDialog`, Active/Inactive `Badge`, color swatches, and CRM Tag `ConfirmDialog` delete (`PASS`)
  - Lead duplicate `409` + override, Claim, Tag attach, CSV export (`PASS`)
  - Lead Convert `Modal` (with and without deal creation) + `"View Converted Deal"` (`PASS`)
  - Company soft-delete `ConfirmDialog` + `409` blocker message (`PASS`)
  - Deal cascade, contact/company mismatch `400`, Kanban drag/keyboard move + closed drop guard, Close Lost & Reopen, concurrent `409`, owner clear, pipeline transfer, List pagination & CSV export (`PASS`)
  - Organization switch cache isolation (`PASS`)
- Sales Rep role (`PASS`): denied on `/crm/settings/pipelines` and `/crm/settings` (`"You do not have access to this CRM view"`), `Export CSV` hidden, Close Won permitted without Reopen.
- Read-Only role (`PASS`): `New deal`, `New Lead`, and `Export CSV` hidden.

## Viewport Matrix (`scrollWidth <= innerWidth`, Sign Out visible, no clipped controls)
Tested on `/crm/settings/pipelines` (with Standard Sales Pipeline selected) and `/crm/settings`:
- Light theme (`1920 px`, `1440 px`, `1280 px`, `390 px`): `0 px` horizontal overflow (`scrollWidth === innerWidth`) and `Sign Out` visible on all 8 captures (`light-*.png`).
- Dark theme (`1280 px` & `390 px`): `0 px` horizontal overflow and `Sign Out` visible on all 4 route captures plus `dark-pipelines-confirm-1280.png` (`dark-*.png`).

## Dark Theme Contrast & Glass Surface Audit (`1280 px` & `390 px`)
Measured from computed styles on `/crm/settings/pipelines` and `/crm/settings`:
- Theme tokens: `data-theme="dark"`, `.dark` class applied, `color-scheme: dark`.
- Glass chrome: header and sidebar chrome use `backdrop-filter: blur(12px)`; `ConfirmDialog` overlays use `var(--glass-backdrop)`.
- Opaque content surfaces: Card containers and stage panels report `alpha === 1` and `backdropFilter: "none"`.
- Measured dark contrast ratios:
  - Page title (`h1`): `17.49:1` (`rgb(241, 245, 249)` on `rgb(10, 15, 26)`)
  - Body description: `9.21:1` (`rgb(168, 181, 199)` on `rgb(10, 15, 26)`)
  - Sidebar link: `17.34:1` (`rgb(241, 245, 249)` on `rgb(11, 16, 29)`)
  - Primary button: `5.46:1` (`rgb(15, 23, 41)` on `rgb(128, 130, 244)`)
  - Card & Input/Select text: `16.51:1` (`rgb(241, 245, 249)` on `rgb(16, 22, 35)`)
  - Stage/Source Badge text: `9.45:1` (`rgb(134, 233, 187)` on `rgb(15, 51, 38)`)

## Out-of-Scope Finding Observed During Chromium QA
- Browser console warning/error on `/crm/settings`: `Pattern attribute value ^[a-z0-9][a-z0-9_-]*$ is not a valid regular expression: Uncaught SyntaxError: Invalid regular expression: /^[a-z0-9][a-z0-9_-]*$/v: Invalid character in character class`.
- Location: [frontend/app/(dashboard)/crm/settings/page.tsx](../../frontend/app/(dashboard)/crm/settings/page.tsx#L198) (`#sourceCode` `pattern="^[a-z0-9][a-z0-9_-]*$"`, preserved from pre-R2d code). Left unmodified under R2d's no-behavior-change rule.
