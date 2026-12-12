# CRM 2A and 2B browser verification

## 1. Baseline

12 December 2026 (Asia/Calcutta). Fetched origin and verified a clean, synchronized `main` at `a759c54`. Read the project status and the last five commits. [Baseline CI 48938611457](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48938611457)

## 2. Setup

Used headless Chromium with Puppeteer, screenshots, and console and network listeners. The QA frontend was `http://localhost:3002`. The browser resolved localhost to the isolated IPv6 loopback backend at `http://localhost:8000`, preserving the configured Content Security Policy. The backend ran via `scripts/dev-start.ps1` with a process-scoped `RemoteSigned` policy after confirming Alembic was already at `20261211_0012`. The frontend ran via `npm run dev -- --port 3002`.

The first backend launch returned `PSSecurityException` and `UnauthorizedAccess` with the message “running scripts is disabled on this system.” The first frontend launch reported port 3000 occupied and selected port 3001. A backend attempt at port 8001 then started successfully, but the browser blocked registration because the frontend CSP permitted `http://localhost:8000`. [Alternate-port screenshot](2a-2b-evidence/setup-csp.png)

## 3. Test data and roles

Registered a fake Admin and created **QA Test Org** through the UI. Invited two reserved example.com addresses using the UI and accepted the invitations through the UI using a loopback SMTP inbox configured for this run. Both Sales Rep and Read-Only signed in successfully. All test records belong to the new QA organizations. The 26 pagination fixtures used authenticated browser requests. [Invitation setup](2a-2b-evidence/invitation-setup.png)

## 4. All 21 test results

| # | Test | Result | Observation |
|---|---|---|---|
| 1 | Default pipeline and stages | PASS | “Standard Sales Pipeline” contained New, Qualified, Proposal, Negotiation, Closed Won, and Closed Lost. [Screenshot](2a-2b-evidence/default-pipeline.png) |
| 2 | Admin sidebar and permission count | PASS | All six CRM entries were visible. Dashboard displayed 48 effective permissions. [Screenshot](2a-2b-evidence/admin-dashboard.png) |
| 3 | Pipeline and stage settings | PASS | Created QA Expansion. Added, edited, moved a stage up and down, and deleted it. Submitting a duplicate pipeline name and archiving the default pipeline each returned `409` and displayed the API message. |
| 4 | Lead creation and duplicate warning | PASS | Lead creation returned `201`. A duplicate returned `409` and displayed a warning. |
| 5 | Claim, edit, tag, search, filter, and export a lead | PASS | Claimed a lead, changed its status to Qualified, attached QA Priority, searched and filtered the list, and received CSV. |
| 6 | Convert with and without a deal | PASS | The first conversion produced company and contact links. The second produced a deal and the View Converted Deal link opened its detail. |
| 7 | Companies, contacts, and guarded deletion | PASS | Created two fake companies and a contact for each. Company deletion with an active contact returned `409` and displayed the guard. |
| 8 | New deal, pipeline and stage cascade, filtered contacts | PASS | The open stages loaded for the selected pipeline. Alder Company showed its contact, and the saved deal contained both IDs. |
| 9 | Reject a mismatched contact | PASS | The selector excluded Birch Contact for Alder Company. Substituting that fake contact in the outgoing browser POST returned `400` and showed the API message. |
| 10 | Kanban stage, card, count, and total | PASS | A new deal appeared in New with the column count and USD total. |
| 11 | Pointer drag and keyboard move | PASS | Real Chromium mouse drag moved a card from Proposal to Negotiation. The keyboard stage control moved a different card and returned `200`. |
| 12 | Reject closed-stage drops | PASS | Native Chromium `dragstart` fired, and dropping on Closed Won sent no move request. The card stayed in Negotiation. A separate browser drop-event check also confirmed the closed column rejected the drop. |
| 13 | Close Won, Close Lost, and Reopen | PASS | The close dialog disabled submission without a reason. Won and Lost succeeded, and the Lost deal reopened into Qualified. |
| 14 | Conflict when saving in two tabs | PASS | The first save returned `200`. The stale save returned `409` and showed the version conflict and Reload. [Screenshot](2a-2b-evidence/version-conflict.png) |
| 15 | Clear owner and reload | PASS | Assigned the Admin, cleared the owner, and verified Unassigned after reload. |
| 16 | Transfer between pipelines | PASS | The open deal transferred to QA Expansion. The closed deal offered no transfer control. |
| 17 | Deal filters, search, pagination, and CSV | PASS | Pipeline and Open/Won filters and search worked. Next showed one remaining row, Previous showed 25, and export contained all 26 filtered fixtures. |
| 18 | Sales Rep restrictions | PASS | Saw and closed an owned deal. Admin deal, Reopen, Export, and Pipelines navigation were absent. The direct pipeline-settings URL displayed the permission guard. |
| 19 | Read-Only restrictions | PASS | Viewed deal board, deal detail, and leads. Create, edit, and delete controls were absent. |
| 20 | Organization switch isolation | PASS | Switched from the populated QA Test Org to a second newly created QA Isolation Org. The first organization's deal disappeared from the board and the Leads page displayed its empty state. [Screenshot](2a-2b-evidence/isolation-leads.png) |
| 21 | Layout at all four widths | FAIL | Page-level overflow and off-screen controls reproduced. See the per-width matrix and screenshots below. |

## 5. BLOCKERS

Alternate-port startup initially blocked all authenticated workflows. On `http://localhost:3002/login`, clicking Create Account with the API runtime configured at port 8001 should submit to that configured address. Chrome blocked `POST http://localhost:8001/api/v1/auth/register` before it reached the network, and the UI displayed “Unable to reach authentication service.” The console named the `connect-src 'self' http://localhost:8000 https:` restriction. The run continued on port 8000. Likely file `frontend/next.config.ts`, where the CSP is generated. [Screenshot](2a-2b-evidence/setup-csp.png)

## 6. BUGS

- **Deals board overflow.** On `/crm/deals`, sign in as Admin and wait for the default six-column board. At 1920, 1440, 1280, and 390 px, the page should keep its shell and controls within the viewport while the board scrolls within its own container. The document measured 1985 px at each width, the sidebar shrank to 149 px, labels wrapped, and Sign Out and rightmost columns were outside the initial viewport. Filters and Export also moved off screen at narrower widths. No associated HTTP error. Likely files `frontend/app/(dashboard)/crm/deals/page.tsx` and `frontend/components/layout/app-shell.tsx`. [1920](2a-2b-evidence/layout-deals-1920.png) · [1440](2a-2b-evidence/layout-deals-1440.png) · [1280](2a-2b-evidence/layout-deals-1280.png) · [390](2a-2b-evidence/layout-deals-390.png)
- **Mobile shell and content overflow.** At 390 px, open `/crm/settings/pipelines` and select Standard Sales Pipeline, open `/crm/leads` with test leads, or open `/settings/organizations`. The header, sidebar, and page controls should fit or reflow. Sign Out was off screen on all three pages. Stage controls, lead filters and pagination, and organization or branch form controls were partially off screen on their respective pages. Sidebar labels wrapped. No associated HTTP error. Likely shared file `frontend/components/layout/app-shell.tsx`, plus the individual route layouts and lead table. [Pipelines](2a-2b-evidence/layout-pipelines-390.png) · [Leads](2a-2b-evidence/layout-leads-390.png) · [Organizations](2a-2b-evidence/layout-organizations-390.png)

- **Invalid native slug validator.** On `/settings/organizations`, type `INVALID!` in Slug. The input should report a pattern mismatch. Chromium rejected the HTML pattern `^[a-z0-9][a-z0-9-]*$` in Unicode Sets mode with `Invalid character class`, and `patternMismatch` was false. The invalid probe was not submitted. Valid organization creation passed. Likely file `frontend/app/(dashboard)/settings/organizations/page.tsx:128`. [Screenshot](2a-2b-evidence/org-slug-pattern.png)

## 7. POLISH

- **Board, List, and New deal share the same appearance.** Open `/crm/deals` under Admin at any requested width. The active view and the create action should be visually distinguishable. All three backgrounds measured `rgb(37, 99, 235)`. No associated request error. Likely file `frontend/app/(dashboard)/crm/deals/page.tsx`. [Screenshot](2a-2b-evidence/layout-deals-1440.png)
- **Wide stage edit rows.** Open `/crm/settings/pipelines`, select the default pipeline, and inspect a stage at desktop widths. Field groups should remain easy to scan. The stage rows stretched to 1566, 1086, and 926 px at 1920, 1440, and 1280 respectively. No associated request error. Likely file `frontend/app/(dashboard)/crm/settings/pipelines/page.tsx`. [Screenshot](2a-2b-evidence/layout-pipelines-1920.png)

## 8. Layout by page and viewport

| Page | 1920 px | 1440 px | 1280 px | 390 px |
|---|---|---|---|---|
| Deals | 1985 px document; Sign Out and final column clipped. [Image](2a-2b-evidence/layout-deals-1920.png) | 1985 px document; Status, Sign Out, and right-hand columns off screen. [Image](2a-2b-evidence/layout-deals-1440.png) | 1985 px document; Tag and Status, Sign Out, and additional columns off screen. [Image](2a-2b-evidence/layout-deals-1280.png) | 1985 px document; filters, Export, Sign Out, and most columns off screen. [Image](2a-2b-evidence/layout-deals-390.png) |
| Pipelines | No document overflow; 1566 px stage form. [Image](2a-2b-evidence/layout-pipelines-1920.png) | No document overflow; 1086 px stage form. [Image](2a-2b-evidence/layout-pipelines-1440.png) | No document overflow; 926 px stage form. [Image](2a-2b-evidence/layout-pipelines-1280.png) | 616 px document; Sign Out, archive, and stage controls off screen. [Image](2a-2b-evidence/layout-pipelines-390.png) |
| Leads | No document overflow or clipped controls. [Image](2a-2b-evidence/layout-leads-1920.png) | No document overflow or clipped controls. [Image](2a-2b-evidence/layout-leads-1440.png) | No document overflow or clipped controls. [Image](2a-2b-evidence/layout-leads-1280.png) | 1001 px document with test leads; Sign Out, filters, and pagination off screen. [Image](2a-2b-evidence/layout-leads-390.png) |
| Organizations | No document overflow or clipped controls. [Image](2a-2b-evidence/layout-organizations-1920.png) | No document overflow or clipped controls. [Image](2a-2b-evidence/layout-organizations-1440.png) | No document overflow or clipped controls. [Image](2a-2b-evidence/layout-organizations-1280.png) | 618 px document; Sign Out and organization and branch controls off screen. [Image](2a-2b-evidence/layout-organizations-390.png) |

On the overflowed screens the sidebar contracted from 256 px to roughly 149–151 px. Users & Invites, Profile & Sessions, and Sources & Tags wrapped. The Deals board measured 1788 px inside the overflowed page. The horizontal overflow was at document level.

## 9. Console and network

| Status | Method and URL | Observation |
|---|---|---|
| No HTTP response | `POST http://localhost:8001/api/v1/auth/register` | Browser CSP rejected the alternate API origin. |
| 404 | `GET http://localhost:3002/favicon.ico` | Repeated browser resource error during startup. |
| 409 | `POST http://localhost:8000/api/v1/crm/pipelines` | Expected duplicate pipeline name guard. |
| 409 | `PATCH http://localhost:8000/api/v1/crm/pipelines/8f32add5-7843-4f79-a6fd-98f43324df06` | Expected default pipeline archive guard. |
| 409 | `POST http://localhost:8000/api/v1/crm/leads` | Expected duplicate lead warning. |
| 409 | `DELETE http://localhost:8000/api/v1/crm/accounts/62564f6e-bc0c-448f-b917-2f7a84194431` | Expected active-contact guard. |
| 400 | `POST http://localhost:8000/api/v1/crm/deals` | Expected company/contact mismatch rejection. |
| 409 | `PATCH http://localhost:8000/api/v1/crm/deals/30fad770-b9f8-41b5-94de-78e3b4e6bbb1` | Expected stale version rejection in the second tab. |
| No HTTP status | `GET http://localhost:8000/api/v1/crm/pipelines?active_only=false` and `?active_only=true`, scoped deal detail GETs, and in-flight deal list/Kanban search GETs | Chromium reported `net::ERR_ABORTED` during mounting, navigation, and rapid filter changes. The final matching requests populated the views. |

Chromium also logged `Invalid character class` when compiling the organization slug pattern. [Captured events by step](2a-2b-evidence/browser-events.json)

Guard responses also produced Chrome's standard “Failed to load resource” console lines. The expected guard messages were verified in the UI.

## 10. 2A assessment

The lead, company, and contact workflows in steps 4–7 passed. At 390 px, the Leads page required sideways scrolling to reach controls.

## 11. 2B assessment

Default provisioning, pipeline configuration, the deal creation cascade, close and reopen, stale saves, owner clearing, transfer, and list workflows passed. Mouse and keyboard movement, closed-stage rejection, and tenant switching passed. The populated Deals board overflowed at all four widths.

## 12. Evidence

Screenshots show fake QA records. The run used the original browser security policy and reduced the setup failures by changing only process configuration. Final functional results were 20 PASS and one FAIL for responsive layout. The cross-company negative case intentionally intercepted an outgoing browser request because the selector itself excluded the mismatched contact.

## 13. Commit and CI

This QA report, screenshot evidence, and the project status update form the documentation commit. The tested application baseline was `a759c54`. [Baseline CI](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/48938611457)

## 14. Stop point

Browser QA ended at Sub-Phase 2B. Findings are recorded for follow-up.
