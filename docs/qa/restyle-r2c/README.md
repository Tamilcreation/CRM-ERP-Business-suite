# CRM Restyle R2c QA (Leads, Contacts, Companies & DateInput)

Date: 2026-12-12
Scope: Phase R2c restyle — Leads (list, create, edit, detail, Convert `Modal`), Contacts (list, create/edit, detail), Companies (list, create/edit, detail), and `DateInput` single-icon / native dark `color-scheme` fix. No backend, migration, RLS, API, or permission logic changes.

## Automated & Local Checks
- `npm run lint` (`eslint`) -> clean pass
- `npm run build` (`next build`) -> clean pass (22 routes built)
- `npm run typecheck` (`tsc --noEmit`) -> clean pass
- `npm test` (`jest`) -> 17 suites / 70 tests passing (64 existing + 6 new R2c tests)
- `DateInput` single native icon + dark `color-scheme: dark` -> verified in headless Chromium (no duplicate SVG icon overlay)

## Full 21-Step Functional QA in Light Theme (Admin, Sales Rep, Read-Only)
Tested against live FastAPI + PostgreSQL 16 + Redis + local SMTP capture:
- Admin workflows:
  - Sidebar CRM visibility, default pipeline, pipeline CRUD + active-deal delete 409 guard (`PASS`)
  - Lead duplicate email 409 conflict + `"Create anyway"` override + phone/company warnings (`PASS`)
  - Lead Claim, Tag attach/detach, filter combinations, CSV export (`PASS`)
  - Lead Conversion via shared `Modal` (with and without deal creation) + `"View Converted Deal"` link (`PASS`)
  - Company soft-delete `ConfirmDialog` + 409 blocker message naming contacts/deals (`PASS`)
  - Deal cascade, contact/company mismatch guard, Kanban drag/keyboard moves, Close Won/Lost & Reopen, concurrent 409 version conflict, owner clear & pipeline transfer, List pagination & CSV export (`PASS`)
  - Active organization switch tenant cache isolation (`PASS`)
- Sales Rep role (`PASS`): restricted from Pipelines settings (`"You do not have access to this CRM view"`), Export CSV hidden, can Close Won own deals without Reopen.
- Read-Only role (`PASS`): `New deal`, `New Lead`, and `Export CSV` hidden across CRM views.

## Viewport Matrix (`scrollWidth <= innerWidth`, Sign Out visible, no clipped controls)
Tested on `crm/leads`, `crm/leads/new`, `crm/leads/[id]`, `crm/leads/[id]/edit`, `crm/contacts`, `crm/contacts/[id]`, `crm/accounts`, `crm/accounts/[id]`:
- Light theme: `1920 px`, `1440 px`, `1280 px`, `390 px` -> `0 px` horizontal overflow (`scrollWidth === innerWidth`) and Sign Out visible on all 32 viewport captures (`light-*.png`).
- Dark theme: `1280 px` and `390 px` -> `0 px` horizontal overflow and Sign Out visible on all 16 viewport captures plus `dark-leads-convert-modal-1280.png` (`dark-*.png`).

## Dark Theme Contrast & Glass Surface Audit (`1280 px` & `390 px`)
Measured from computed styles across all 8 R2c routes at `1280 px` and `390 px`:
- Theme tokens: `data-theme="dark"`, `.dark` class applied, `color-scheme: dark`.
- Glass chrome: header and sidebar chrome use `backdrop-filter: blur(12px)`; modals use `var(--glass-backdrop)` overlay.
- Opaque content surfaces: `<section>`, card containers, and data panels report `alpha === 1` and `backdropFilter: "none"`.
- Measured dark contrast ratios (minimums across all checked routes):
  - Page title (`h1`): `rgb(241, 245, 249)` on `rgb(10, 15, 26)` -> `17.49:1`
  - Body description: `rgb(168, 181, 199)` on `rgb(10, 15, 26)` -> `9.21:1`
  - Sidebar link: `rgb(241, 245, 249)` on `rgb(11, 16, 29)` -> `17.34:1`
  - Primary button: `rgb(15, 23, 41)` on `rgb(128, 130, 244)` -> `5.46:1`
  - Card & Input/Select text: `rgb(241, 245, 249)` on `rgb(16, 22, 35)` -> `16.51:1`
  - Table cell/header: `rgb(168, 181, 199)` on `rgb(24, 31, 47)` -> `7.92:1`

## Out-of-Scope Finding Observed Under `next start`
- Requesting `/dev/components` under `npx next start` returned HTTP `200` with the prerendered `DashboardLayout` shell (`"Verifying authenticated session..."`) rather than HTTP `404`.
- Root cause: `frontend/app/(dashboard)/layout.tsx` (line 1) and `frontend/app/(dashboard)/dev/components/page.tsx` (line 1) are `"use client"` modules, so `next build` emits a static shell (`○ /dev/components`) instead of executing server-side `notFound()`. Left unmodified in R2c (outside scope).
