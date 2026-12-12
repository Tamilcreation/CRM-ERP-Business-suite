# 2A/2B Frontend Layout Fix Verification

Verified in headless Chromium (`playwright-core`) against the local backend (`http://localhost:8002`) and frontend (`http://localhost:8080`, `NEXT_PUBLIC_API_BASE_URL=http://localhost:8002`).

## Before / After Viewport Matrix

Baseline measurements from [2A/2B Browser Test](../2a-2b-browser-test.md):

| Page | Viewport | Before (`scrollWidth` / notes) | After (`scrollWidth`) | Overflow | `Sign Out` Visible | Key Layout Check | Screenshot |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Deals | 1920 px | 1985 px (65 px overflow, sidebar 151 px) | 1920 px | 0 px | Yes (`1800..1896`) | Sidebar `256 px`, 6 columns `288 px`, board scroll `1616 / 1788` | [deals-1920.png](deals-1920.png) |
| Deals | 1440 px | 1985 px (545 px overflow, sidebar 151 px) | 1440 px | 0 px | Yes (`1320..1416`) | Sidebar `256 px`, board `1136 / 1788` | [deals-1440.png](deals-1440.png) |
| Deals | 1280 px | 1985 px (705 px overflow, sidebar 149 px) | 1280 px | 0 px | Yes (`1160..1256`) | Sidebar `256 px`, board `976 / 1788` | [deals-1280.png](deals-1280.png) |
| Deals | 390 px | 1985 px (1595 px overflow, clipped) | 390 px | 0 px | Yes (`282..378`) | Drawer closed (`aside=0 px`), board `366 / 1788` | [deals-390.png](deals-390.png) |
| Pipelines | 1920 px | Stage form 1566 px wide | 1920 px | 0 px | Yes (`1800..1896`) | Stage form `846 px` (`max-w-4xl`), Color `<select>` | [pipelines-1920.png](pipelines-1920.png) |
| Pipelines | 1440 px | Stage form 1086 px wide | 1440 px | 0 px | Yes (`1320..1416`) | Stage form `846 px` | [pipelines-1440.png](pipelines-1440.png) |
| Pipelines | 1280 px | Stage form 926 px wide | 1280 px | 0 px | Yes (`1160..1256`) | Stage form `846 px` | [pipelines-1280.png](pipelines-1280.png) |
| Pipelines | 390 px | 616 px (226 px overflow) | 390 px | 0 px | Yes (`282..378`) | Stage form `316 px`, drawer closed | [pipelines-390.png](pipelines-390.png) |
| Leads | 1920 px | 1920 px | 1920 px | 0 px | Yes (`1800..1896`) | Table fits (`1614 / 1614`) | [leads-1920.png](leads-1920.png) |
| Leads | 1440 px | 1440 px | 1440 px | 0 px | Yes (`1320..1416`) | Table fits (`1134 / 1134`) | [leads-1440.png](leads-1440.png) |
| Leads | 1280 px | 1280 px | 1280 px | 0 px | Yes (`1160..1256`) | Table fits (`974 / 974`) | [leads-1280.png](leads-1280.png) |
| Leads | 390 px | 1001 px (611 px overflow) | 390 px | 0 px | Yes (`282..378`) | Table scrolls inside `overflow-x-auto` (`364 / 842`) | [leads-390.png](leads-390.png) |
| Organizations | 1920 px | 1920 px | 1920 px | 0 px | Yes (`1800..1896`) | Cards aligned cleanly | [organizations-1920.png](organizations-1920.png) |
| Organizations | 1440 px | 1440 px | 1440 px | 0 px | Yes (`1320..1416`) | Cards aligned cleanly | [organizations-1440.png](organizations-1440.png) |
| Organizations | 1280 px | 1280 px | 1280 px | 0 px | Yes (`1160..1256`) | Cards aligned cleanly | [organizations-1280.png](organizations-1280.png) |
| Organizations | 390 px | 618 px (228 px overflow) | 390 px | 0 px | Yes (`282..378`) | Cards stacked (`drawerBefore=false`, opens & closes cleanly) | [organizations-390.png](organizations-390.png) |

## Additional Functional & Gating Checks

- **Deals controls:** Segmented `Deal view` group (`Board` `aria-pressed="true"`, `List` `aria-pressed="false"`) visually separated from primary `New deal` (`rgb(37, 99, 235)`) and secondary `Export CSV`.
- **Kanban interactions:** `Load more (1)`, keyboard `Move to stage…`, and pointer drag-and-drop (`Deal 02`) all succeeded.
- **Mobile drawer (390 px):** Closed by default (`open=false`), opens via menu button (`open=true`), closes cleanly (`open=false`). See [mobile-drawer-open-390.png](mobile-drawer-open-390.png).
- **Organization slug:** Invalid slug displays `#orgSlugError` alert without Chromium `Invalid character class` console error; valid slug creates organization.
- **Favicon & alternate-port CSP:** `GET /favicon.ico` returned HTTP `200`; CSP header emitted `connect-src 'self' http://localhost:8002;` with zero port `8000` reference and zero CSP console violations.
- **Sales Rep gating:** Confirmed zero `Pipelines` link, zero `Export CSV` button, and zero `Reopen` button on a closed deal. See [sales-rep-deals-1280.png](sales-rep-deals-1280.png).
