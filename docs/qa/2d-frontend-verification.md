# CRM 2D frontend verification

## Environment

Headless Chromium against the production build served by `next start`. The local API used a dedicated QA process, fake users and organizations, and a loopback mail catcher. Direct access to `/dev/components` returned HTTP `404`.

## Reports and permissions

| Role | Observed result |
| --- | --- |
| Organization Admin | Reports link and all four panels. Overview showed EUR 400.50 and USD 11.25 separately. Pipeline and source definitions were selectable. Each export endpoint returned CSV. |
| Sales Manager | All four panels, both visible currencies, and CSV controls. |
| Read-Only | All four panels and both visible currencies. Export controls were absent. |
| Default Sales Rep | Reports link was absent and direct navigation displayed the permission guard. |
| Opt-in Sales Rep | All applicable panels with only the Rep's GBP 17.37 deal value. The other members' EUR and USD values and export controls were absent. |

Jest exercises the exact report-read plus deal-read role, denied sections, zero-denominator rates, source pagination, leap-day Through conversion, errors and retry, CSV authorization and errors, and a response completing during an organization switch.

## Layout and contrast

| Theme | Viewports | Page overflow | Muted KPI label contrast | Chart bar/track contrast |
| --- | --- | --- | --- | --- |
| Light | 1920, 1440, 1280, 390 px | None | 6.66:1 | 4.69:1 |
| Dark | 1280, 390 px | None | 7.92:1 | 6.32:1 |

Report date inputs, selects, and buttons measured at least 44 px high at 390 px. Sign Out stayed visible. Wide report tables scroll inside their keyboard-focusable regions. [Dark desktop](2d-evidence/dark-reports-1280.png) · [Dark mobile](2d-evidence/dark-reports-390.png)

## CRM regression

The original 21 checks ran against the same production build. Steps 5, 11, and 14 passed on focused reruns that submitted the Leads search explicitly, foregrounded Chromium for native drag and keyboard input, and used a fresh deal for the two-tab version conflict.

| # | Check | Result |
| --- | --- | --- |
| 1 | Default pipeline and six stages | Pass |
| 2 | Admin navigation and effective permissions | Pass |
| 3 | Pipeline management, stage changes, and archive guard | Pass |
| 4 | Lead creation and duplicate message | Pass |
| 5 | Claim, edit, tag, search, filter, and export a lead | Pass on rerun |
| 6 | Convert leads with and without a deal | Pass |
| 7 | Companies, contacts, and guarded deletion | Pass |
| 8 | New deal, stage cascade, and filtered contacts | Pass |
| 9 | Reject a mismatched contact | Pass |
| 10 | Kanban card, count, and amount | Pass |
| 11 | Chromium pointer drag and keyboard stage move | Pass on rerun |
| 12 | Closed-stage drop rejected | Pass |
| 13 | Close Won, Close Lost, and Reopen | Pass |
| 14 | Two-tab version conflict and Reload | Pass on rerun |
| 15 | Clear deal owner and reload | Pass |
| 16 | Transfer between pipelines | Pass |
| 17 | Deal filters, pagination, search, and CSV | Pass |
| 18 | Sales Rep scope and restrictions | Pass |
| 19 | Read-Only access and mutation controls | Pass |
| 20 | Organization switch isolation | Pass |
| 21 | 36 route and viewport combinations at the four required widths | Pass |

The regression produced expected validation and conflict responses, and request cancellations during navigation. The optional extra invitation for the custom-role fixture hit the local invitation throttle after repeated QA setup runs.
