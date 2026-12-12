# Business Suite Design System (R1 Foundation)

Centralized design tokens, typography scale, application shell, and shared primitives for the Business Suite ERP + CRM frontend.

## 1. Design Philosophy

- **Modern Minimal Enterprise SaaS:** High information density with calm contrast, crisp 1 px hairline borders, and minimal elevation on flat surfaces.
- **Role-Separated Chrome & Workspace:** Deep navy/graphite sidebar navigation (`--sidebar`) anchors context against a soft neutral workspace canvas (`--background`) and crisp white surfaces (`--card`).
- **Controlled Elevation & Glass:** Cards and tables stay flat (`--shadow-card`). Subtle frosted glass (`overlay-glass` using `--glass-bg` and `--glass-blur`) is reserved strictly for floating overlays: modals, confirm dialogs, dropdown menus, and toasts.
- **Token-Only Components:** Components reference CSS variables and Tailwind theme aliases exclusively; hard-coded hex values are forbidden inside component files.
- **Dark Theme Ready:** `.dark` overrides are prepared in [tokens.css](../../frontend/styles/tokens.css), though dark mode UI toggling is intentionally deferred.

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
- `AppShell` (`layout/app-shell.tsx`): Navy/graphite desktop sidebar (`w-sidebar` expanded / `w-sidebar-collapsed` collapsed), mobile `<dialog id="mobile-navigation">` drawer below `md`, constrained `Active Organization` switcher (`390 px` overflow-safe), `Account menu` dropdown, always-visible `Sign Out`, and `max-w-content` workspace container.
- `PageHeader` (`layout/page-header.tsx`): Optional `breadcrumbs`, `.type-page-title`, supporting description, and wrapping action slot.

### Controls & Inputs (`ui/`)
- `Button` (`ui/button.tsx`): `primary` (`default`), `secondary`, `outline`, `ghost`, `danger` (`destructive`); sizes `default`, `sm`, `lg`, `icon`; `44 px` minimum touch target below `sm` (`min-h-[44px] sm:h-...`).
- `SegmentedControl` (`ui/segmented-control.tsx`): Accessible `role="group"` view toggle with `aria-pressed` state.
- `Input` (`ui/input.tsx`), `SearchField` (`ui/search-field.tsx`), `Select` (`ui/select.tsx`), `DateInput` (`ui/date-input.tsx`), `Label` (`ui/label.tsx`): Consistent hairline borders, focus rings, `aria-invalid` error borders, and `44 px` mobile hit height.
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
- `DevComponentPreviewPage` (`app/(dashboard)/dev/components/page.tsx`): Excluded from navigation; returns HTTP `404` (`notFound()`) whenever `process.env.NODE_ENV !== "development"`.

## 5. Usage Rules

1. Never use raw hex colors inside components; add or reuse a semantic token in `styles/tokens.css`.
2. Preserve existing `aria-label`, visible button labels (such as `Sign Out`), and `min-w-0` flex constraints so `390 px` mobile views never introduce document horizontal overflow.
3. Keep `overlay-glass` restricted to `Modal`, `DropdownMenu`, and `Toaster`; keep data cards, tables, and form containers opaque for visual calm and readability.
