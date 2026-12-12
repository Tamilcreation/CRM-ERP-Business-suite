# Frontend Restyle R2a — Chromium Light & Dark Verification

Verified on 12 December 2026 against commit `4779e04` using real PostgreSQL 16 + Redis + FastAPI (`127.0.0.1:8002`) + Next.js (`localhost:8080`) + headless Playwright Chromium.

## Commits Verified

- `b7248df` — `style(ui): refine dark theme WCAG AA tokens and chrome glass variables` ([CI 48957163504](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48957163504))
- `319e500` — `feat(ui): add no-flash theme system and persistent sidebar store` ([CI 48957727839](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48957727839))
- `6f7ea20` — `feat(ui): add theme menu and glass chrome to app shell` ([CI 48958277392](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48958277392))
- `4779e04` — `test(ui): add R2a theme, no-flash init, and shell persistence tests` ([CI 48958805966](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48958805966))

## Content-Security-Policy (Unchanged)

- **Production (`buildCspHeader(false)` in `frontend/next.config.ts`):**
  `default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self' <NEXT_PUBLIC_API_BASE_URL origin>; frame-ancestors 'none'; base-uri 'self'; form-action 'self';`
- **Dev QA (`next dev`, port `8002`):**
  `default-src 'self'; script-src 'self' 'unsafe-inline' 'unsafe-eval'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self' http://localhost:8002; frame-ancestors 'none'; base-uri 'self'; form-action 'self';`
- `THEME_INIT_SCRIPT` executes inside `<head>` using the existing `'self' 'unsafe-inline'` policy without adding `'unsafe-eval'`, wildcards, or script hashes that would invalidate Next.js inline hydration scripts.

## 21-Step Functional & Role QA (Light Theme)

All 21 functional steps and RBAC checks passed against live PostgreSQL + Redis:
- **Admin:** Default pipeline provisioning & stages (Steps 1–3), duplicate lead email 409 + allow-duplicate override + warnings (Step 4), lead claim + tags + unassigned filter + CSV export (Step 5), lead conversion without & with deal (Step 6), company delete guard 409 (Step 7), deal contact cascade + mismatched contact 400 (Steps 8–9), Kanban drag, keyboard move, and closed-stage drop guard (Steps 10–12), deal close & reopen (Step 13), optimistic concurrency 409 across two tabs (Step 14), owner clear + pipeline transfer (Steps 15–16), deal list pagination + CSV export (Step 17), and organization switch tenant cache clear (Step 20).
- **Sales Rep (`step18_salesRep`):** `Pipelines` nav link and `Export CSV` hidden, `Close Won` succeeds on owned deal, `Reopen` remains hidden, direct `/crm/settings/pipelines` blocked with access guard.
- **Read-Only (`step19_readOnly`):** `New deal`, `Export CSV`, and `New Lead` controls remain hidden.
- **Chrome & Shell Checks:** Zero placeholder global search or notifications bell (`noPlaceholderHeaderControls: true`), desktop sidebar collapse state persisted across reload (`sidebarCollapsedPersisted: true`), dark theme pre-paint active at `domcontentloaded` (`darkNoFlashOnReload: true`).
- **Console Errors:** Zero React/hydration errors; only expected HTTP 409 / 400 error responses intentionally triggered during Steps 3, 4, 7, 9, and 14.

## Light Theme Responsive Matrix (`1920`, `1440`, `1280`, `390 px`)

Every light page measured `overflowPx = 0` (`scrollWidth === innerWidth`), visible `Sign Out`, and `blur(12px)` on `.chrome-header` and `.chrome-sidebar`:

| Page | `1920 px` | `1440 px` | `1280 px` | `390 px` | Screenshots |
| --- | --- | --- | --- | --- | --- |
| `/crm/deals` (Board) | 0 px | 0 px | 0 px | 0 px | `light-deals-{1920,1440,1280,390}.png` |
| `/crm/settings/pipelines` | 0 px | 0 px | 0 px | 0 px | `light-pipelines-{1920,1440,1280,390}.png` |
| `/crm/leads` | 0 px | 0 px | 0 px | 0 px | `light-leads-{1920,1440,1280,390}.png` |
| `/settings/organizations` | 0 px | 0 px | 0 px | 0 px | `light-organizations-{1920,1440,1280,390}.png` |

## Dark Theme Responsive, Contrast & Opaque Content Check (`1280` & `390 px` only)

Every dark page across `1280 px` and `390 px` verified:
- `overflowPx = 0`, `Sign Out` visible, `html.dark` active, `headerBackdrop: blur(12px)`, `asideBackdrop: blur(12px)`
- Content surfaces (`SECTION`, `TABLE`, `FORM` containers) have `backdropFilter: none` and opaque `rgba(..., 1)` card backgrounds where styled as surfaces.
- Computed Chromium WCAG AA contrast ratios across all measured pages (`deals`, `pipelines`, `leads`, `organizations` at `1280 px` and `390 px`):

| Element | Computed Foreground | Computed Surface | Contrast Ratio | Requirement |
| --- | --- | --- | --- | --- |
| Page title (`h1`) | `rgb(241, 245, 249)` | `rgb(10, 15, 26)` | `17.49:1` | >= 4.5:1 / 3:1 large |
| Body description | `rgb(168, 181, 199)` | `rgb(10, 15, 26)` | `9.21:1` | >= 4.5:1 |
| Sidebar link | `rgb(241, 245, 249)` | `rgb(11, 16, 29)` | `17.34:1` | >= 4.5:1 |
| Primary button | `rgb(15, 23, 41)` | `rgb(128, 130, 244)` | `5.46:1` | >= 4.5:1 |
| Card text & Inputs | `rgb(241, 245, 249)` | `rgb(16, 22, 35)` | `16.51:1` | >= 4.5:1 |
| Table header / cells | `rgb(168, 181, 199)` | `rgb(24, 31, 47)` | `7.92:1` | >= 4.5:1 |

Screenshots stored in this directory:
- `dark-deals-1280.png`, `dark-deals-390.png`
- `dark-pipelines-1280.png`, `dark-pipelines-390.png`
- `dark-leads-1280.png`, `dark-leads-390.png`
- `dark-organizations-1280.png`, `dark-organizations-390.png`
