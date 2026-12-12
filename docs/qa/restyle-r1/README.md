# R1 Restyle Browser Verification

Verified in headless Chromium (`playwright-core`) against the local backend (`http://127.0.0.1:8002`) and Next.js frontend (`http://localhost:8080`, `NEXT_PUBLIC_API_BASE_URL=http://localhost:8002`).

## Before / After Viewport Matrix

Baseline measurements from [2a-2b-browser-test.md](../2a-2b-browser-test.md) and layout-fix round ([layout-fix/README.md](../layout-fix/README.md)):

| Page | Viewport | Original QA Baseline | Layout Fix (`8edf600..b6aa4bd`) | R1 Restyle (`a7eb90d..d598c32`) | Overflow | `Sign Out` Visible | Key R1 Measurements | Screenshot |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Deals | 1920 px | 1985 px (65 px overflow) | 1920 px | 1920 px | 0 px | Yes (`1800..1896`) | Sidebar `256 px` navy (`rgb(20, 28, 46)`), board `1344 / 1788` inside `max-w-content` | [deals-1920.png](deals-1920.png) |
| Deals | 1440 px | 1985 px (545 px overflow) | 1440 px | 1440 px | 0 px | Yes (`1320..1416`) | Sidebar `256 px`, board `1136 / 1788` | [deals-1440.png](deals-1440.png) |
| Deals | 1280 px | 1985 px (705 px overflow) | 1280 px | 1280 px | 0 px | Yes (`1160..1256`) | Sidebar `256 px`, board `976 / 1788` | [deals-1280.png](deals-1280.png) |
| Deals | 390 px | 1985 px (1595 px overflow) | 390 px | 390 px | 0 px | Yes (`282..378`, 44 px tall) | Drawer closed (`aside=0 px`), board `366 / 1788` | [deals-390.png](deals-390.png) |
| Pipelines | 1920 px | Stage form 1566 px | 1920 px (846 px form) | 1920 px | 0 px | Yes (`1800..1896`) | Stage form `846 px` (`max-w-4xl`) | [pipelines-1920.png](pipelines-1920.png) |
| Pipelines | 1440 px | Stage form 1086 px | 1440 px (846 px form) | 1440 px | 0 px | Yes (`1320..1416`) | Stage form `846 px` | [pipelines-1440.png](pipelines-1440.png) |
| Pipelines | 1280 px | Stage form 926 px | 1280 px (846 px form) | 1280 px | 0 px | Yes (`1160..1256`) | Stage form `846 px` | [pipelines-1280.png](pipelines-1280.png) |
| Pipelines | 390 px | 616 px (226 px overflow) | 390 px (316 px form) | 390 px | 0 px | Yes (`282..378`, 44 px tall) | Stage form `316 px`, stacked fields | [pipelines-390.png](pipelines-390.png) |
| Leads | 1920 px | 1920 px | 1920 px | 1920 px | 0 px | Yes (`1800..1896`) | Table container `1342 / 1342` | [leads-1920.png](leads-1920.png) |
| Leads | 1440 px | 1440 px | 1440 px | 1440 px | 0 px | Yes (`1320..1416`) | Table container `1134 / 1134` | [leads-1440.png](leads-1440.png) |
| Leads | 1280 px | 1280 px | 1280 px | 1280 px | 0 px | Yes (`1160..1256`) | Table container `974 / 974` | [leads-1280.png](leads-1280.png) |
| Leads | 390 px | 1001 px (611 px overflow) | 390 px | 390 px | 0 px | Yes (`282..378`, 44 px tall) | Table scrolls inside `overflow-x-auto` (`364 / 854`) | [leads-390.png](leads-390.png) |
| Organizations | 1920 px | 1920 px | 1920 px | 1920 px | 0 px | Yes (`1800..1896`) | Cards aligned inside `max-w-content` | [organizations-1920.png](organizations-1920.png) |
| Organizations | 1440 px | 1440 px | 1440 px | 1440 px | 0 px | Yes (`1320..1416`) | Cards aligned | [organizations-1440.png](organizations-1440.png) |
| Organizations | 1280 px | 1280 px | 1280 px | 1280 px | 0 px | Yes (`1160..1256`) | Cards aligned | [organizations-1280.png](organizations-1280.png) |
| Organizations | 390 px | 618 px (228 px overflow) | 390 px | 390 px | 0 px | Yes (`282..378`, 44 px tall) | Cards stacked cleanly | [organizations-390.png](organizations-390.png) |

## Behavioral & Gating Verification

- **Account Menu (`DropdownMenu`):** Opened via `Account menu` button on desktop (`1280 px`) and dismissed cleanly via `Escape`.
- **Deals behaviors:** `Load more (1)`, keyboard `Move to stage…`, and pointer drag-and-drop (`Deal 02`) all succeeded.
- **Dev Preview (`/dev/components`):** Rendered shared primitives cleanly in `development` mode ([dev-components-1280.png](dev-components-1280.png)); gated with `notFound()` in production and excluded from sidebar navigation.
- **Sales Rep gating:** Confirmed `Pipelines` nav link count `0`, `Export CSV` button count `0`, and `Reopen` button count `0` on closed deal ([sales-rep-deals-1280.png](sales-rep-deals-1280.png)).
- **Console errors:** `0` across all visited routes.
