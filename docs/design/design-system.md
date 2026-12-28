# Business Suite Design System

Centralized design tokens, light/dark themes, typography scale, application shell, and shared primitives for the Business Suite ERP + CRM frontend.

## 1. Design Philosophy

- **Modern Minimal Enterprise SaaS:** High information density with calm contrast, crisp 1 px hairline borders, and minimal elevation on flat surfaces.
- **Role-Separated Chrome & Workspace:** Deep navy/graphite sidebar navigation (`--sidebar`) anchors context against a soft neutral workspace canvas (`--background`) and crisp opaque content surfaces (`--card`).
- **Controlled Elevation & Glass:** Cards, tables, forms, and numeric displays sit on **opaque** surfaces (`--card`, `--surface-subtle`, `--shadow-card`). Subtle frosted glass (`--glass-blur: 12px`) is reserved strictly for shell chrome (`.chrome-header` using `--chrome-header-bg`, `.chrome-sidebar` using `--chrome-sidebar-bg`) and floating overlays (`.overlay-glass` using `--glass-bg`: modals, confirm dialogs, dropdown menus, and toasts).
- **Token-Only Components:** Components reference CSS variables and Tailwind theme aliases exclusively; hard-coded hex values are forbidden inside component files.
- **Light / Dark / System Themes:** `.dark` overrides are defined in [tokens.css](../../frontend/styles/tokens.css) and toggled cleanly across `light`, `dark`, and `system` modes without first-paint flash or CSP loosening.

## 2. Design Tokens (`frontend/styles/tokens.css`)

| Role | CSS Variable | Tailwind Alias | Light Value / Purpose |
| --- | --- | --- | --- |
| Workspace canvas | `--background` | `bg-background` | `225 33% 97.5%` soft neutral workspace |
| Primary surface | `--card` / `--surface` | `bg-card`, `bg-surface` | `0 0% 100%` crisp surface |
| Subtle surface | `--surface-subtle`, `--muted` | `bg-surface-subtle` | `224 31% 95.5%` table heads, toolbar wells |
| Hover surface | `--surface-hover`, `--accent` | `hover:bg-surface-hover` | `224 32% 93.5%` row/item hover |
| Raised overlay | `--surface-raised`, `--popover` | `bg-popover`, `overlay-glass` | `0 0% 100%` + translucent backdrop blur |
| Primary text | `--foreground` | `text-foreground` | `222 47% 11%` (>15:1 contrast on light surfaces) |
| Muted text | `--muted-foreground` | `text-muted-foreground` | `215 19% 35%` (>6.6:1 WCAG AA contrast) |
| Hairline & input border | `--border`, `--border-strong` | `border-border`, `border-border-strong` | `220 20% 88%` / `220 18% 76%` |
| Brand primary (Indigo) | `--primary`, `--primary-hover` | `bg-primary`, `hover:bg-primary-hover` | `245 58% 51%` (>8:1 contrast with white) |
| Secondary accent (Teal) | `--teal`, `--teal-subtle`, `--teal-subtle-foreground` | `bg-teal`, `bg-teal-subtle` | `175 77% 26%` (>5.4:1 contrast with white) |
| Semantic success | `--success`, `--success-subtle`, `--success-border` | `bg-success-subtle`, `text-success` | Emerald tones (>5:1 AA contrast) |
| Semantic warning | `--warning`, `--warning-subtle`, `--warning-border` | `bg-warning-subtle`, `text-warning` | Amber tones (>6.8:1 AA contrast) |
| Semantic danger | `--destructive`, `--danger-subtle`, `--danger-border` | `bg-destructive`, `bg-danger-subtle` | Crimson (`0 74% 42%`, >6.4:1 contrast) |
| Sidebar chrome | `--sidebar`, `--sidebar-surface`, `--sidebar-hover`, `--sidebar-border`, `--sidebar-foreground`, `--sidebar-muted`, `--sidebar-accent` | `bg-sidebar`, `bg-sidebar-surface`, `text-sidebar-foreground`, `text-sidebar-muted` | Navy/graphite chrome (`222 39% 13%`), muted contrast ~7.0:1 |
| Focus ring | `--ring`, `--shadow-focus` | `focus-visible:ring-ring` | 2 px ring + 2 px surface offset |
| Radii | `--radius-xs` .. `--radius-lg`, `--radius-pill` | `rounded-xs` .. `rounded-lg` | `4 px`, `6 px`, `8 px`, `12 px`, `9999 px` |
| Shadows | `--shadow-card`, `--shadow-raised` | `shadow-card`, `shadow-raised` | Subtle hairline card shadow; deeper overlay shadow |
| Spacing & Motion | `--space-1` .. `--space-8`, `--transition-fast` | Tailwind spacing scale | `4 px` base grid, `150 ms` ease-out transitions |
| Shell geometry | `--sidebar-width`, `--sidebar-width-collapsed`, `--header-height`, `--content-max-width` | `w-sidebar`, `w-sidebar-collapsed`, `max-w-content` | `256 px` / `64 px` sidebar, `56 px` header, `1344 px` max content |
| Chrome glass | `--chrome-header-bg`, `--chrome-sidebar-bg`, `--glass-blur` | `.chrome-header`, `.chrome-sidebar` | Light: `rgb(255 255 255 / 0.86)` header, `rgb(20 27 45 / 0.94)` sidebar, `12 px` blur; Dark: `rgb(15 23 39 / 0.84)` header, `rgb(11 16 29 / 0.92)` sidebar |

### Dark Theme Overrides (`.dark` in `frontend/styles/tokens.css`, R2a)

- Workspace & opaque surfaces: `--background: 222 44% 7%`, `--card: 222 39% 10%`, `--surface-raised: 222 36% 12%`, `--surface-subtle: 222 32% 14%`, `--surface-hover: 222 30% 18%`.
- Inks & muted copy: `--foreground: 210 40% 96%` (~17.5:1 on background, ~16.5:1 on cards), `--muted-foreground: 215 22% 72%` (>7.9:1 on table/card surfaces).
- Brand & semantic accents calibrated for WCAG AA across **both** solid button labels (`--primary-foreground: 222 47% 11%`) and card text (`>= 5.2:1` contrast): `--primary: 239 84% 73%`, `--teal: 172 66% 45%`, `--success: 158 64% 52%`, `--warning: 43 96% 58%`, `--destructive: 0 84% 72%`.
- Deep navy/graphite sidebar: `--sidebar: 224 45% 8%`, `--sidebar-surface: 224 38% 14%`, `--sidebar-hover: 224 40% 11%`, `--sidebar-border: 224 30% 18%`, `--sidebar-foreground: 210 40% 96%`, `--sidebar-muted: 218 22% 72%`.

## 2A. Theme System & No-Flash Persistence (R2a)

- `frontend/lib/theme.ts`: Stores the user preference (`"light" | "dark" | "system"`) in `localStorage` (`bs_theme`) and syncs the `bs_theme` cookie (`SameSite=Lax`, `Path=/`, max-age 1 year) inside `try/catch` guards. Exports synchronous `THEME_INIT_SCRIPT`.
- `frontend/app/layout.tsx`: Renders `<html lang="en" suppressHydrationWarning>` with `<head><script dangerouslySetInnerHTML={{ __html: THEME_INIT_SCRIPT }} /></head>` so `.dark` and `data-theme` apply synchronously before first paint. This fits the existing production CSP (`script-src 'self' 'unsafe-inline'`) with no policy loosening and avoids adding hashes to `script-src` (which would disable `'unsafe-inline'` for Next.js hydration scripts).
- `frontend/components/theme-provider.tsx`: Exposes `useTheme()` (`preference`, `resolvedTheme`, `setPreference`), reacts live to `(prefers-color-scheme: dark)` media changes when set to `"system"`, and initializes safely after hydration without React hydration warnings.
- `frontend/stores/workspace-store.ts`: Persists desktop sidebar collapse state (`bs_sidebar_collapsed`) in `localStorage` via `hydrateSidebar()` / `toggleSidebar()` wrapped in `try/catch`.

Legacy CRM selectors (`.crm-surface`, `.crm-panel`, `.crm-status-badge`, `.crm-alert-*`, `.crm-select`) in [crm-tokens.css](../../frontend/styles/crm-tokens.css) map directly onto these tokens so CRM routes inherit the R1 palette automatically.

## 3. Typography Scale (`frontend/styles/globals.css`)

Uses the configured application font stack with numeric alignment where financial values appear:

| Role | Class | Style |
| --- | --- | --- |
| Page title | `.type-page-title` | `24 px`, `font-semibold`, `-0.02em` tracking |
| Section heading | `.type-section-heading` | `16 px`, `font-semibold`, `-0.01em` tracking |
| Card title | `.type-card-title` | `15 px`, `font-semibold`, `-0.01em` tracking |
| Table header | `.type-table-header` | `11 px`, `font-semibold`, uppercase, `0.06em` tracking |
| Body | `.type-body` | `14 px` / `20 px` line-height |
| Supporting text | `.type-supporting` | `12 px` / `16 px` line-height, muted ink |
| Label | `.type-label` | `14 px`, `font-medium` |
| Numeric KPI | `.type-kpi` | `24 px`, `font-semibold`, `tabular-nums`, `-0.02em` tracking |

## 4. Shared Component Inventory (`frontend/components/`)

### Layout
- `AppShell` (`layout/app-shell.tsx`): `.chrome-sidebar` frosted navy/graphite desktop sidebar (`w-sidebar` expanded / `w-sidebar-collapsed` collapsed with persisted `localStorage` state) and mobile `<dialog id="mobile-navigation">` drawer below `md`; includes permission-gated `Platform`, `CRM`, `Sales` (`Products`, `Price Books`, `Quotations`, `Sales Orders`), `Inventory`, `Procurement`, and `Finance` navigation groups; sticky `.chrome-header` with constrained `Active Organization` switcher (`390 px` overflow-safe), `Theme` dropdown menu (`Light`, `Dark`, `System` — compact icon-only touch target below `sm`), `Account menu` dropdown, and always-visible `Sign Out`; `max-w-content` opaque workspace container. No unbacked notification bell or global search bar is rendered.
- `PageHeader` (`layout/page-header.tsx`): Optional `breadcrumbs`, `.type-page-title`, supporting description, and wrapping action slot.

### Controls & Inputs (`ui/`)
- `Button` (`ui/button.tsx`): `primary` (`default`), `secondary`, `outline`, `ghost`, `danger` (`destructive`); sizes `default`, `sm`, `lg`, `icon`; `44 px` minimum touch target below `sm` (`min-h-[44px] sm:h-...`).
- `SegmentedControl` (`ui/segmented-control.tsx`): Accessible `role="group"` view toggle with `aria-pressed` state.
- `Input` (`ui/input.tsx`), `SearchField` (`ui/search-field.tsx`), `Select` (`ui/select.tsx`), `DateInput` (`ui/date-input.tsx`), `Label` (`ui/label.tsx`): Consistent hairline borders, focus rings, `aria-invalid` error borders, and `44 px` mobile hit height. `DateInput` relies solely on the native `<input type="date">` indicator without a duplicate overlay icon, paired with `color-scheme: light` on `:root` and `color-scheme: dark` on `.dark` in `styles/tokens.css`.
- R2c & R2d CRM pages (`crm/leads/**`, `crm/contacts/**`, `crm/accounts/**`, `crm/settings/pipelines`, `crm/settings`): List views use `PageHeader`, `FilterToolbar`, `DataTable` inside `overflow-x-auto`, `Pagination`, `Skeleton`, `EmptyState`, and `ErrorState` (`title=""` so only exact API error text renders). Forms group fields into themed `Card` sections with `Select`/`Input`/`Label`. Detail and settings views pair summary `Card` headers, stage/tag color swatch dots backed by CSS tokens, status `Badge` pills (`Active`/`Inactive`, `Open`/`Won`/`Lost`), `ConfirmDialog` deactivate/archive/delete guards, `Modal` for Lead conversion (`"Also create a deal"` & `"View Converted Deal"`), and `Toast` notifications backed by `sr-only` status announcements.
- R3a platform pages (`(auth)/layout.tsx`, `(auth)/login/page.tsx`, `dashboard/page.tsx`, `settings/organizations/page.tsx`, `settings/profile/page.tsx`): Authentication uses a centered `bg-background` shell with a single grouped credentials `Card`, inline `aria-describedby` field hints/errors, and an `ErrorState` API error banner. `Dashboard` surfaces four real-data summary cards (`Authenticated User`, `Active Organization`, `Effective Permissions`, `Backend Readiness`) plus `Skeleton`/`ErrorState` `Retry`. `Organizations & Branches` and `Profile & Sessions` pair `Breadcrumbs`, `PageHeader`, `Badge` counts/status (`Current Session` teal badge), `Skeleton`, `EmptyState`, `ErrorState` `Retry`, `Toast`, and `ConfirmDialog` session revocation.
- R3b platform pages (`settings/users/page.tsx`, `settings/roles/page.tsx`, `settings/audit-logs/page.tsx`): `Users & Invites` pairs Invite/Accept cards with Member & Invitation lists using `Select`, status `Badge`s, `Skeleton`, `EmptyState`, `ErrorState` `Retry`, `Toast`, and `ConfirmDialog` on destructive role replacement/removal, member suspension, and invitation revocation. `Roles & RBAC` groups role chips and permission checklist checkboxes by module (`crm`, `organizations`, `rbac`, `users`, `audit`) with counts, keyboard-accessible `aria-expanded` collapsible groups, `SearchField` filtering, and `System` `Badge`s. `Audit Logs` combines `FilterToolbar`, `DataTable`, `Pagination`, `Skeleton`, `EmptyState`, `ErrorState` `Retry`, and an API-backed row detail `Modal`.
- `Badge` (`ui/badge.tsx`): `default`, `secondary`, `teal`, `outline`, `success`, `warning`, `danger`.

### Data Display & Feedback (`ui/`)
- `Card`, `CardHeader`, `CardTitle`, `CardDescription`, `CardContent`, `CardFooter` (`ui/card.tsx`)
- `DataTable` (`ui/data-table.tsx`): Wraps tables in an `overflow-x-auto` accessible scroll region (`role="region"`), supports skeleton loading rows and empty-state rendering.
- `Pagination` (`ui/pagination.tsx`): Range summary (`tabular-nums`) and wrapped `Previous` / `Next` controls.
- `FilterToolbar` (`ui/filter-toolbar.tsx`): Wrapping filter row container with optional trailing actions.
- `Breadcrumbs` (`ui/breadcrumbs.tsx`): `<nav aria-label="Breadcrumb">` with `aria-current="page"`.
- `EmptyState` (`ui/empty-state.tsx`), `Skeleton` (`ui/skeleton.tsx`), `ErrorState` (`ui/error-state.tsx`).

### Floating Overlays (`ui/` + `stores/toast-store.ts`)
- `Modal` & `ConfirmDialog` (`ui/modal.tsx`): `role="dialog"`, `aria-modal="true"`, `Tab` / `Shift+Tab` focus trap, `Escape` dismissal, backdrop click dismissal, focus restoration to the invoking trigger, `overlay-glass` panel.
- `DropdownMenu` (`ui/dropdown-menu.tsx`): `role="menu"` / `role="menuitem"`, `ArrowDown` / `ArrowUp` / `Home` / `End` / `Escape` keyboard navigation, outside-click close, `overlay-glass` menu panel.
- `Toaster` & `toast()` (`ui/toast.tsx`, `stores/toast-store.ts`): Zustand-backed floating notifications mounted once inside `Providers` (`components/providers.tsx`).

### Development-Only Preview
- `DevComponentPreviewPage` (`app/(dashboard)/dev/components/page.dev.tsx`): Excluded from navigation and excluded from production builds via `pageExtensions` in `frontend/next.config.ts` (`process.env.NODE_ENV === "development"` resolves `.dev.tsx`; production `next build` / `next start` serves HTTP `404`).

### CRM tasks and record timelines (2C)

- The Tasks workspace uses `PageHeader`, `FilterToolbar`, `DataTable`, and `Pagination`. At mobile widths, each task row groups its badges, due date, assignee, parent link, and actions in the primary cell. Controls and parent links use 44 px touch targets. The table retains its accessible scroll region.
- Record timelines use opaque `Card` surfaces, a wrapping `SegmentedControl`, semantic `Badge` labels, and kind icons. Cards show the author, formatted and relative time, and permission-gated actions. Long record titles and note text wrap within the card.
- Create and edit use a single responsive `Modal` for each intent. Tall forms scroll inside the dialog. Deletion uses `ConfirmDialog`, success uses `Toast`, and a version conflict shows exact API text with a Reload action.
- The Tasks workspace and record timelines use the existing light and dark tokens. Chromium screenshots and measured contrast are in [2C frontend verification](../qa/2c-frontend-verification.md).

### CRM Reports (2D)

- `/crm` combines `PageHeader`, `Breadcrumbs`, `FilterToolbar`, and native `DateInput` fields for the inclusive UTC date range. Pipeline and source `Select` controls wrap with the panel's Refresh and CSV buttons.
- Reports use opaque `Card` surfaces and tabular KPI values. Each panel has its own skeleton, empty state, and exact API error text with Retry. A denied section is omitted. An authorized empty section retains its own empty state.
- Funnel and source charts use CSS count bars inside semantic `DataTable` rows with the count in text. Keyboard users can focus and scroll the table region. Amounts stay in separate currency rows or list items, and source pagination uses the shared `Pagination` controls.
- The report page uses existing light and dark tokens, with 44 px report controls on mobile. Browser measurements and screenshots are in [2D frontend verification](../qa/2d-frontend-verification.md).

### Sales Workflows (2E)

- Catalog, Pricing, Quotations, and Orders (`/sales/products`, `/sales/price-books`, `/sales/price-books/[id]`, `/sales/quotations/**`, `/sales/orders/**`) and `DealLinesPanel` (`components/sales/deal-lines-panel.tsx`) reuse `PageHeader`, `Breadcrumbs`, `FilterToolbar`, `DataTable`, `Pagination`, `Card`, `Badge`, `Modal`, `ConfirmDialog`, `Skeleton`, `EmptyState`, and `ErrorState` with zero new CSS tokens or npm dependencies.
- Shared Sales helpers (`components/sales/sales-helpers.tsx`, `sales-route-guard.tsx`, `document-line-modal.tsx`, `bulk-reassign-modal.tsx`): exact decimal string formatting (`formatMoney`) and integer-scaled `BigInt` line previews (`computeDecimalLineTotal`), strict per-currency summary grouping (`groupTotalsByCurrency`, never summing across currencies), R1 semantic status `Badge` mappings (`SalesStatusBadge`), exact API error rendering with `409` `Reload` (`SalesFeedback`), and `sales:quotations:override_price` gating on manual unit price overrides.
- Accepted quotations, confirmed sales orders, and manual `Amount`/`Currency` inputs on deals with active lines lock clearly in the UI.

### Procurement Workflows (3B)

- Suppliers, Purchase Requisitions, Purchase Orders, and Goods Receipts (`/procurement/suppliers/**`, `/procurement/requisitions/**`, `/procurement/orders/**`, `/procurement/receipts/**`) plus the Organization Settings `"Procurement Policy"` card (`/settings/organizations`) reuse the R1/R2 primitives, semantic status `Badge` mappings (`ProcurementStatusBadge`), `Idempotency-Key` `useIdempotencyIntent/runOnce` guards, `expected_version` `409` `Reload` edit-state resets (`ProcurementFeedback`), `ProcurementRouteGuard`, and `44 px` mobile controls with zero new CSS tokens.
- Shared Procurement helpers (`components/procurement/procurement-helpers.tsx`): `{currency} {amount}` formatting via `formatMoney` with strict per-currency summary grouping (`groupTotalsByCurrency`), explicit `"Service — Not receivable"` badges on service lines inside POs and GRN modals, inline per-SKU over-receipt `409` alerts inside GRN creation, explicit `403` Segregation of Duties guidance when self-approval is disabled, and immutable posted GRN banners alongside inline Return-to-Supplier (`RTS`) commercial vs valuation cost breakdowns.
- Live Chromium QA across Light/Dark themes and `1920`, `1440`, `1280`, and `390 px` viewports (`40/40` checks) verified zero horizontal overflow, clean modal legibility, and `>= 44 px` interactive controls ([Phase 3B Live QA Report](../qa/phase3b-live-qa-report.md)).

### Finance & General Ledger Workflows (3C — DONE)

- General Ledger routes (`/finance`, `/finance/coa`, `/finance/periods`, `/finance/journals`, `/finance/journals/[id]`, `/finance/reports`) plus the Organization Settings `"Finance Policy"` card (`/settings/organizations`) reuse R1/R2 primitives (`PageHeader`, `Breadcrumbs`, `Card`, `Badge`, `SegmentedControl`, `Modal`, `ConfirmDialog`, `Pagination`, `DateInput`, `Skeleton`, `EmptyState`, `ErrorState`, `Toast`) with zero new CSS tokens or npm dependencies.
- Exact decimal arithmetic (`components/finance/finance-helpers.tsx`): all client-side journal totals and overflow checks use `BigInt` integer minor-unit arithmetic (`parseMoneyToCents`, `formatCents`, `computeJournalTotalsExact`, aligned to `NUMERIC(18, 2)` bounds `MAX_LINE_AMOUNT_CENTS` and `MAX_JOURNAL_TOTAL_CENTS`), never floating-point math. Financial report totals are strictly API-authoritative.
- Navigation, scrolling & safety patterns: `AppShell` (`layout/app-shell.tsx`) uses a viewport-bounded flex shell (`h-dvh overflow-hidden`) with independent desktop sidebar `<nav>` and `<main>` vertical scroll containers, pinned header (`relative z-30 shrink-0`), route scroll reset on forward navigation (preserving desktop sidebar position), and tenant-scoped capture-phase `popstate` restoration. `FinanceRouteGuard` enforces all 16 `FINANCE_PERMS` with generalized `moduleLabel="Finance"` denied messaging (`You do not have access to this Finance view`).
- Live Chromium QA across Light/Dark themes and `1920`, `1440`, `1280`, and `390 px` viewports (`48/48` overflow checks, `0` console/page/`5xx` errors) verified zero horizontal overflow, independent scrolling, `popstate` restoration, and mobile drawer behavior ([Phase 3C Live QA Report](../qa/phase3c-live-qa-report.md)). Shared `<Breadcrumbs>` and inline text links remain `< 40 px` on mobile (non-blocking); all Finance buttons, selects, and inputs use `min-h-[44px] sm:min-h-0`.

### AR Invoicing, Tax/GST & Credit/Debit Notes (3D-1 — DONE, REQUIRES CA REVIEW BEFORE PRODUCTION)

- New routes (`/finance/taxes`, `/finance/invoices`, `/finance/invoices/new`, `/finance/invoices/[id]`, `/finance/notes`, `/finance/notes/new`, `/finance/notes/[id]`, `/finance/reconciliation`) plus `TaxGstPolicyCard` (`/settings/organizations`), Product HSN/SAC & gated default tax rate (`/sales/products`), CRM Account GSTIN/state/country fields (`/crm/accounts`, `/crm/accounts/[id]`), and `SalesOrderArPanel` (`/sales/orders/[id]`) reuse existing R1/R2 primitives and tokens with zero new dependencies.
- Exact `BigInt` tax preview (`components/finance/ar-helpers.tsx`: `computeArLineAmountsExact`, `computeArDocumentTotalsExact`) mirrors `backend/app/modules/ar/money.py` (`ROUND_HALF_UP`, inclusive odd-paisa split with zero drift, CGST Section 170 `-0.49..+0.50` rounding); server totals remain authoritative.
- Error recovery strictly distinguishes stale-version `409` conflicts (`isArVersionConflictError` → shows `Reload latest`) from business-rule `409` errors (`einvoice_required_not_supported`, `einvoice_applicability_unknown`, `void_outside_original_period`, `over_invoicing_blocked`, `order_invoiced_externally`, `invoice_date_before_last_issued`, `period_closed`, etc. → preserves unsaved user input).
- Live Chromium QA across Light/Dark themes and `1920`, `1440`, `1280`, and `390 px` viewports (`96/96` responsive checks, `{}` `< 44 px` mobile controls on `main` buttons/selects/inputs, `0` console/page/`5xx` errors) passed on `business_suite_qa` ([Phase 3D-1 Live QA Report](../qa/phase3d1-live-qa-report.md)). **Requires qualified CA review before production use.**

### Customer Receipts & Advances (3D-3a — DONE, REQUIRES CA REVIEW & DELIVERY/COGS BEFORE PRODUCTION)

- Routes (`/finance/receipts`, `/finance/receipts/settings`, `/finance/receipts/new`, `/finance/receipts/[id]`), enhanced `/finance/reconciliation` (`CustomerAdvancesPanel` for `2410`, `CustomerOutstandingPanel`, enhanced AR Control `1200` showing `net_applied_receipts` and `payments_module_posted`), and AR Invoice detail (`/finance/invoices/[id]`) actions (`Record Receipt`, `All Customer Receipts` with explicit customer-wide scope tooltip & filter banner, derived paid/outstanding and void-blocked notice) reuse R1/R2 primitives, tokens, `FinanceRouteGuard`, `useIdempotencyIntent.runOnce`, and `BigInt` minor-unit math (`computeAllocationSummary`, `formatSignedCents`) with zero new CSS tokens or npm dependencies.
- All 10 `RECEIPTS_3D3A_PERMISSIONS` gate navigation and actions independently; no default grants for non-Admin roles. Unavailable reconciliation values never render as zero. Stale `409` conflicts (`isPaymentVersionConflictError`) surface `Reload latest` while business-rule errors preserve user inputs. All interactive mobile controls (including modal actions) use `min-h-[44px] sm:min-h-0`.
- Verified via OpenAPI/TS contract tests (`25/25`), Jest (`45/45` suites, `397/397` tests), ESLint, `tsc --noEmit`, `next build` (`56/56` routes) in [CI run 52345712707](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52345712707), and live Chromium QA (`20/20` checks, `48/48` Light/Dark responsive checks, `0` `pageerror`/`5xx`/`4xx`; [Phase 3D-3a Live QA Report](../qa/phase3d3a-live-qa-report.md)). **Qualified CA review and Delivery/COGS adoption gates remain required before real business adoption.**

## 5. Usage Rules

1. Never use raw hex colors inside components; add or reuse a semantic token in `styles/tokens.css`.
2. Preserve existing `aria-label`, visible button labels (such as `Sign Out`), and `min-w-0` flex constraints so `390 px` mobile views never introduce document horizontal overflow.
3. Keep frosted glass restricted strictly to `.chrome-header`, `.chrome-sidebar`, and `.overlay-glass` overlays (`Modal`, `DropdownMenu`, `Toaster`); keep data cards, tables, forms, and numeric KPIs opaque for visual calm and WCAG AA readability.
