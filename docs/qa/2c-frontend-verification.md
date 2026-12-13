# CRM 2C frontend verification

## Setup

Verified on 12–13 December 2026 (Asia/Calcutta) in headless Chromium using the existing local Puppeteer installation. The browser used the production Next.js server at `http://localhost:3102` and the existing backend at `http://localhost:8002`. Admin, Sales Rep, and Read-Only signed in to a synthetic QA organization. A loopback mailbox captured the test invitations. The production server returned HTTP 404 for `/dev/components`.

## 2A and 2B regression

| Step | Check | Result |
| --- | --- | --- |
| 1 | Default pipeline contains the six expected stages | Pass |
| 2 | Admin sees CRM navigation, including Tasks, and the dashboard permission count | Pass |
| 3 | Create pipeline, add/edit/reorder/delete a stage, and display default pipeline archive guard | Pass |
| 4 | Create a lead and show the duplicate response | Pass |
| 5 | Claim, edit, tag, apply search and status filter, and export lead CSV with both filters | Pass on rerun |
| 6 | Convert leads with and without a deal, then open View Converted Deal | Pass |
| 7 | Create companies and contacts, then see the linked-company deletion guard | Pass |
| 8 | New deal cascades pipeline and stage and filters contacts by company | Pass |
| 9 | Mismatched company/contact is excluded by the selector and rejected with the API message | Pass |
| 10 | Kanban shows the correct card, count, currency, and total | Pass |
| 11 | Native pointer drag and keyboard move between open stages | Pass on rerun |
| 12 | Closed-stage drop sends no move request | Pass |
| 13 | Close Won and Close Lost require a reason, and a lost deal can reopen | Pass |
| 14 | Two tabs produce a stale deal edit, exact 409 response text, and Reload | Pass on rerun |
| 15 | Clearing the deal owner persists across reload | Pass |
| 16 | Open deal transfers pipelines and the closed deal has no transfer control | Pass |
| 17 | Deals filter, search, CSV export, and pagination from 25 rows to one | Pass |
| 18 | Sales Rep sees and closes own deals, with Reopen, Export, and Pipelines unavailable | Pass |
| 19 | Read-Only sees deal and lead records without mutation controls | Pass |
| 20 | Organization switch excludes the first organization's tasks, leads, and deals | Pass |
| 21 | No document-level horizontal overflow and Sign Out is visible at 1920, 1440, 1280, and 390 px | Pass across 36 route/width combinations |

All 21 steps passed after targeted reruns. The layout matrix covered Deals, Pipelines, Leads, Organizations, Tasks, and lead, contact, company, and deal details. The 36 route/width combinations also passed with light theme forced explicitly.

## 2C role flows

| Role or state | Verified behavior |
| --- | --- |
| Admin | Created, completed, reopened, and deleted a standalone task. Logged an activity, added a note, filtered timeline entries, and deleted an activity. |
| Sales Rep | Saw the exact claim guard, claimed the lead, logged an activity, added a note, and created, completed, and reopened a task. Delete controls were absent. |
| Read-Only | Read the timeline and opened Tasks with mutation controls absent. |
| Converted lead | Retained the timeline and accepted a new note. Activity and task creation controls were hidden. |
| Request contracts | Chromium observed UUID idempotency keys on creates, versions on lifecycle actions, and an empty DELETE body. Jest covers version conflicts, permission gating, and organization-switch cache removal. |

The HTTP 400 and 409 responses for known validation and conflict cases were expected. Chromium also recorded cancelled requests when filters changed before earlier reads finished. An initial regression run lost its Admin session after an environment pause. The pass results use fresh sessions and reruns after browser controls settled.

## Dark theme and mobile

The document width matched the viewport on Tasks and the lead timeline at 1280 and 390 px. Visible task and timeline buttons and form fields measured at least 44 px at 390 px. Each checkbox uses a full-height clickable label.

| Token pair | Contrast |
| --- | --- |
| Foreground on card | 16.53:1 |
| Muted foreground on subtle surface | 7.90:1 |
| Primary foreground on primary | 5.48:1 |
| Danger foreground on danger surface | 7.62:1 |

| Screen | 1280 px | 390 px |
| --- | --- | --- |
| Tasks | [Screenshot](2c-evidence/dark-tasks-1280.png) | [Screenshot](2c-evidence/dark-tasks-390.png) |
| Record timeline | [Screenshot](2c-evidence/dark-timeline-1280.png) | [Screenshot](2c-evidence/dark-timeline-390.png) |

## API coverage limitation

A custom role holding only `crm:tasks:read` can open Tasks but lacks the permissions accepted by `GET /api/v1/crm/owners`. To reproduce, assign a QA membership only that permission, open `/crm/tasks`, and request the owner endpoint. Tasks stays usable and omits the assignee filter for that role. The same directory returns only active members, so historical authors without a directory entry have an Unknown member label. [Owners permission guard](../../backend/app/modules/crm/router.py#L1546) · [Active-member filter](../../backend/app/modules/crm/service.py#L2062)
