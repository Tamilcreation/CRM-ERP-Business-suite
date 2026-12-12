# Platform Restyle R3b QA (Users & Invites, Roles & RBAC, Audit Logs)

Date: 2026-12-12
Scope: Phase R3b restyle (`/settings/users`, `/settings/roles`, `/settings/audit-logs`), invitation revocation client call (`POST /invitations/{id}/revoke`), server-side Audit Logs filter/pagination wiring (`GET /audit-logs`), and `e.g. invitation.created` filter placeholder fix. No backend, migration, RLS, API, authentication, or authorization behavior changes.

## Automated & Local Checks
- `npm run lint` (`eslint .`) -> clean pass
- `npm run build` (`next build`) -> clean pass (`21` production routes built; `/dev/components` excluded)
- `npm run typecheck` (`tsc --noEmit`) -> clean pass
- `npm test` (`jest`) -> 19 suites / 86 tests passing (`81` prior + `5` new R3b tests in `platform-r3b.test.tsx` covering Users/Invites empty & `ErrorState` `Retry`, `ConfirmDialog` role replacement & invitation revocation, module-grouped collapsible role chips & permission checklist filter, `#roleSlug` validation, Audit Logs loading/empty/`ErrorState`/detail `Modal`, and Sales Rep access denial on Roles & Audit Logs)
- `/dev/components` production build gate verified live: `npx next start` `GET /dev/components` -> HTTP `404`

## Full Functional & Light Theme QA (Platform R3b + 21-Step CRM)
Tested live in Chromium against FastAPI + PostgreSQL 16 + Redis + local SMTP capture:
- Users & Invites (`/settings/users`):
  - `r3bInviteAndRevokeUi` (`PASS`): Admin sent invitations via `#inviteEmail` / `#inviteRole`, captured tokens via local SMTP sink, and revoked a pending invitation through `ConfirmDialog` (`"Revoke pending invitation"` -> `"Revoke Invitation"`), updating its status `Badge` to `revoked`.
  - `r3bAcceptInviteUi` (`PASS`): Invited Sales Rep logged in, accepted the token on `/settings/users` (`#acceptToken` -> `"Accept Invitation"`), and switched into the target organization.
  - `r3bChangeRoleConfirmUi` (`PASS`): Admin changed Sales Rep role to `Sales Manager` and back to `Sales Rep` via `ConfirmDialog` (`"Change member role"` -> `"Confirm Role Change"`).
- Roles & RBAC (`/settings/roles`):
  - `r3bRolesGroupedAndCreateUi` (`PASS`): Organization roles display `System` and count `Badge`s with permission chips grouped by module (`crm`, `organizations`, `rbac`, `users`, `audit`), keyboard `Enter` expands/collapses module headers (`aria-expanded`), `#permissionSearch` filters the grouped checklist, and creating custom role `"QA Auditor ..."` appends the new role card cleanly.
- Audit Logs (`/settings/audit-logs`):
  - `r3bAuditFilterAndModalUi` (`PASS`): Filter toolbar (`Action` -> `invitation.created`, `Apply Filters`, `Clear`), `DataTable` (`Timestamp`, `Actor`, `Action`, `Entity`, `Details`), `Pagination`, and `"Audit Event Details"` `Modal` displaying exact API fields (`id`, `created_at`, `resource_type`, `resource_id`, `actor_user_id`, `actor_membership_id`, `tenant_id`, `request_id`, `ip_address`, `user_agent`, `metadata_json`).
- Full 21-step CRM light flow (`step1` through `step20`): all `PASS`.
- Sales Rep (`step18_salesRep`: `PASS`):
  - Denied on `/settings/audit-logs` (`"You do not have access to Audit Logs"`, no `"Audit Logs"` sidebar link) and `/crm/settings/pipelines` (`"You do not have access to this CRM view"`), `Export CSV` hidden, `Close Won` allowed without `Reopen`.
  - Note: in the seeded backend RBAC catalog (`backend/app/modules/rbac/catalog.py`), `ORG_MEMBER_PERMISSION_CODES` grants `rbac:role:read` (read-only) without `rbac:role:manage`, so `/settings/roles` renders read-only for Sales Rep with `"Create Role"` hidden while Jest (`platform-r3b.test.tsx`) also verifies the full `"You do not have access to Roles & RBAC"` state when `rbac:role:read` is absent.
- Read-Only (`step19_readOnly`: `PASS`): `New deal`, `New Lead`, and `Export CSV` hidden.

## Viewport Matrix (`scrollWidth <= innerWidth`, Sign Out visible, no clipped controls)
Tested on `/settings/users`, `/settings/roles`, and `/settings/audit-logs`:
- Light theme (`1920 px`, `1440 px`, `1280 px`, `390 px`): `0 px` horizontal overflow (`docWidth === innerWidth`), `signOutVisible: true`, and `themeAttr: "light"` across all `12` captures (`light-*.png`).
- Dark theme (`1280 px` & `390 px`): `0 px` horizontal overflow, `signOutVisible: true`, and `themeAttr: "dark"` across all `6` route captures plus `dark-users-confirm-1280.png` and `dark-audit-modal-1280.png` (`20` total PNGs in this directory).

## Dark Theme Contrast & Glass Surface Audit (`1280 px` & `390 px`)
Measured from computed styles in dark mode (`data-theme="dark"`):
- Glass chrome: `.chrome-header` and `.chrome-sidebar` report `backdropFilter: "blur(12px)"`; `ConfirmDialog` and `Audit Event Details` `Modal` use `overlay-glass`.
- Opaque content surfaces: Card containers (`DIV`), filter toolbars (`SECTION`), and data containers report `alpha === 1` and `backdropFilter: "none"` (`0` glass elements inside main workspace content).
- Measured dark contrast ratios across `/settings/users`, `/settings/roles`, and `/settings/audit-logs` (`1280 px` & `390 px`):
  - Heading `h1`/`h3`: `17.49:1` (`rgb(241, 245, 249)` on `rgb(10, 15, 26)`)
  - Body description: `9.21:1` (`rgb(168, 181, 199)` on `rgb(10, 15, 26)`)
  - Sidebar link: `17.34:1` (`rgb(241, 245, 249)` on `rgb(11, 16, 29)`)
  - Primary button: `5.46:1` (`rgb(15, 23, 41)` on `rgb(128, 130, 244)`)
  - Card, Input/Select, and Badge/Chip text: `16.51:1` (`rgb(241, 245, 249)` on `rgb(16, 22, 35)`)
