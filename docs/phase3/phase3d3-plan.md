# Phase 3D-3 | Receipts, supplier payments, aging and bank reconciliation

Planning proposal only, 25 December 2026. Approval required before implementation.

## 1. Baseline and constraints

Accepted main at 0c5e9b8cdf98e6a3c6c3fb75cefd28db6d462ccf. All three jobs passed in [CI 51788248353](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/51788248353). Offline Alembic heads returned 20261222_0020 (single repository head). The [live QA report](../qa/phase3d2b-live-qa-report.md) records that revision on disposable PostgreSQL. The latest acceptance supersedes older roadmap rows in [project status](../PROJECT_STATUS.md).

Read together with [inventory and roadmap](phase3-plan.md), [procurement](phase3b-plan.md), [GL](phase3c-plan.md), [AR and 3D split](phase3d-plan.md) and [inventory GL and AP amendments](phase3d2-plan.md). Carry forward A3/A22 effective dates, B1 buyer signs, B1–B10 protections, GRNI Option 1 and existing cutover boundaries. Settlement records money already moved. It confers no authority to move funds. Single organization functional currency only. Qualified CA review and Delivery/COGS adoption gates continue.

## 2. Recommended delivery order

| Slice | Vertical scope | Acceptance gate |
|---|---|---|
| 3D-3a | Shared account setup, payment ledger, customer receipts, initial and later allocations, advances, corrections, AR reads and UI | Partial, split, reversal and historical AR tie out under contention |
| 3D-3b | Supplier disbursement records using the same engine, bill allocations, supplier advances, AP reads and UI | Buyer note signs, RTS and unchanged GRNI proven with accepted fixtures |
| 3D-3c | Both aging reports, open-item drilldown, control bridges and CSV | Every bucket and exception reproducible at historical dates |
| 3D-3d | Manual CSV import, matching, statement close and reopen | Duplicate import, outstanding items and consecutive statements proven |

Each slice includes permissions, generated contracts, rollback tests, live evidence and green CI before acceptance. Ship allocation and reversal with each direction. Delay exposure of AP writes until all bill and note guards are active. Bank matching consumes existing GL activity independently of invoice settlement.

## 3. Operator workflows

1. Select organization, direction, CRM account or procurement supplier and mapped account. Record effective date, method, amount, external evidence and optional memo. Save draft, edit with version, submit for independent review. Drafts reserve nothing. Reject with reason to edit, invalidate submission on change or cancel an unposted draft. Assign tenant/FY receipt or payment number on posting only.
2. Load all eligible issued invoices or posted bills for that party with dated notes, previous applications and remaining capacity. Select full balance to settle exactly, enter less to leave partial, or split across distinct rows. Validate each row and sum server-side. Require explicit confirmation of any remainder. Show journal and resulting balances. Poster checks actual movement and posts atomically. Return linked journal, applications and available advance.
3. For an advance select no rows. For excess apply only the amount due and hold the rest for that party. Later select an available payment and one or more documents, submit a dated application for review and post the reclassification. Never silently spread a credit across parties or infer a refund. A mistaken split requires an exact linked unapplication then a fresh allocation.
4. For a duplicate warning inspect existing reference, amount, date and evidence. Replay a lost response with its original key. Block a reused hard identity. If the bank actually moved money twice, require two distinct verified movement IDs and independent review, hold excess as advance. Correct a duplicate book entry with reversal. Keep a genuine subsequent return of funds pending a separately approved refund workflow.
5. Require reason, evidence, fresh versions and independent approval to reverse. Undo dependent applications newest first. Reverse the entire original posting including its initial splits, restore residuals and link both histories. For a wrong initial target with valid cash movement prefer unapply to advance, then reapply. If initial splits were previously unapplied, reverse the remaining control exposure plus outstanding advance exactly once (section 6). Block matched movements until authorized unmatch. Preserve the original number and duplicate evidence.

## 4. Tenant data model

Proposed PostgreSQL relations. Every business row has tenant_id, UUID id, UNIQUE(tenant_id,id), creation timestamp and actor. All parent references below include tenant_id on both sides with restrictive deletes, including mappings, GL entries/lines, documents, parties, evidence and reversal links. Reference tenant membership for actors using the existing membership key. Derive tenant from authenticated context. Enable and FORCE RLS with USING and WITH CHECK tenant_id = current_app_tenant_id() on every new tenant table including staging, command and link tables. No runtime bypass. Test missing context and cross-tenant direct SQL.

| Proposed relation | Required content and constraints |
|---|---|
| fin_payment_accounts | Active cash/bank GL leaf, method allowlist, masked label, currency, version, effective range, unique tenant GL mapping. Versioned control/deposit/prepayment settings with posting snapshots |
| fin_payments | Direction, exactly one crm_account_id or supplier_id per direction, mapping, currency, positive gross, posting date, method, original and normalized reference, evidence ID, maker, status, version and unique tenant number. Unique tenant/account/direction/stable movement ID across posted history |
| fin_payment_events | Immutable post, apply, unapply or reverse batch with payment FK, effective date, signed advance delta, actor, reason, mapping snapshot, command and unique JE link. One initial post and at most one full reversal per payment via partial unique indexes |
| fin_payment_allocations | Event FK, exactly one invoice_id or bill_id, positive amount, optional original allocation FK for exact undo. Unique target per event per kind and unique undo per original. Initial rows belong to post |
| fin_payment_proposals and lines | Versioned pending splits and corrections, typed target FKs, captured versions, submitter, decision and reason. One execution per proposal |
| fin_bank_statements and lines | Bank mapping, period, opening/closing, currency, file digest, status/version. Line number, booking/value dates, signed nonzero amount, raw reference, normalized identity and review state. Unique account/file digest and statement/line number within tenant |
| fin_bank_matches and links | Review group, statement, decision metadata, typed statement-line and journal-line children, exact amounts and release records. Unique active ownership of each side across statements |
| fin_payment_commands | Actor, operation, key, canonical digest, result and durable business event identity. Unique tenant/actor/operation/key |

Index tenant first for party/date, both target/date paths via event join, payment events, statement account/date and unmatched references. Use composite child keys to bind lines to their statement and events to payment. Enforce same party, direction, currency, target status, linked original amount and account under locks with deferred constraint checks for cross-row totals. Reject direct updates/deletes of posted facts and child inserts into sealed batches. Keep mutable review/version state separate from sealed facts. Restrict writes to validated transitions. Preserve existing GL and document immutability triggers.

## 5. Cash, dates and precision

Resolve active, postable leaf IDs by tenant configuration and validate type/subtype each time. Template candidates are 1110 cash, 1120 bank, 1200 AR and 2100 AP. Use existing control settings. Prefer dedicated liability under customer deposits (2400) and dedicated supplier advance asset under prepaid (1400), after chart review. Avoid mixing deferred revenue or ordinary expenses into advance balances. Reject missing, shared across incompatible roles, inactive, group or remapped historical IDs. Reserve new advance leaves from manual use. Reconcile bank accounts individually.

Cash requires a unique voucher. Transfer and UPI require a bank movement reference. Record cleared amounts only. Reject cross-currency documents, accounts, files and payloads. Freeze currency while history exists. Use Decimal and NUMERIC(18,2), finite positive money strings, reject excess scale before DB coercion, overflow and floats. Use signed amounts only for defined deltas and statement flows. Consume posted rounded grand totals exactly. No fresh GST, PPV, invoice rounding or balancing penny.

Use organization business dates, reject future dates and closed/locked periods. Validate fiscal year and period again under lock for every posting, application and correction. Require date at least the latest participating document, payment, note and dependent event date. Serialize same-day changes by sequence. Reject backdating across later dependencies or finalized bank cutoffs. Keep original fiscal snapshots. Use the established GL reversal rules, block unsupported cross-period corrections pending policy approval.

## 6. Independent journal checks

INR examples with zero opening balances except indicated documents. Use the 3C posting service, source_module payments and stable event UUID with source_type and source_event. Preserve native GL reversal linkage. Every row balances independently.

| Event | Debit | Credit | Independent check |
|---|---|---|---|
| Full receipt on invoice 472 | Bank 472 | AR 472 | 472 − 472 = 0 due |
| Separate receipt 900 against 600 and 500 | Bank 900 | AR 600 + AR 250 + customer deposits 50 | 600 + 250 + 50 = 900, second open 250 |
| Apply remaining 50 | Customer deposits 50 | AR 50 | 250 − 50 = 200 open, deposits zero |
| Undo that application | AR 50 | Customer deposits 50 | 200 + 50 = 250 open, bank unchanged |
| Reverse original 900 after undo | AR 850 + customer deposits 50 | Bank 900 | 250 + 850 = 1100 open, net bank zero |
| Standalone customer advance 300 | Cash 300 | Customer deposits 300 | AR unchanged, available 300 |
| Supplier payment 800 against 717 due | AP 717 + supplier advances 83 | Bank 800 | 717 + 83 = 800, AP zero |
| Apply 60 to new bill 100 | AP 60 | Supplier advances 60 | 100 − 60 = 40 due, 83 − 60 = 23 available |
| Undo 60 then reverse 800 | Supplier advances 60 then Bank 800 | AP 60 then AP 717 + supplier advances 83 | Two JEs, AP restored to 817, advance zero |
| Supplier advance only 125 | Supplier advances 125 | Bank 125 | AP unchanged, available 125 |

For initial unapplication debit AR and credit deposits (AP side debit supplier advances and credit AP). Example receipt 100 initially fully applied, then released to deposit. Final cancellation debits deposits 100 and credits bank 100. Implement as exact inverse release plus exact inverse receipt in one transaction if required by GL linkage. Never reverse the cash leg twice. Statement matching has zero GL effect.

## 7. Open items and historical reconciliation

Use dated events as authority. Keep existing amount_paid storage at zero and derive API paid fields from net applications, subject to contract sign-off. Replace zero-only void guards in both services with locked event checks. Never mutate issued/posted snapshots. Preserve existing issue/post and void status semantics, exports and audit trails. Show settlement state separately. Reject voids crossing any active settlement or dated dependency, including backdated voids before an undo. Keep original note, quantity, RTS and void constraints.

At cutoff D include effective documents dated through D with void_date null or greater than D. Include applied amounts through D less only undos effective through D. Aggregate by original document before joining to avoid multiplying notes. Standalone excess credit stays visible as a signed credit. Block new reducing notes that would consume paid capacity until unapplication. Preserve previously valid historical credits. Increasing notes reopen capacity.

- AR = invoice + linked debit − linked credit − net applied receipts. Compare with debit minus credit on 1200.
- AP = bill + linked credit − linked debit − net applied payments. Compare with credit minus debit on 2100.
- Advance = gross effective money less active allocations, zero after full reversal. Reconcile separately by liability credit or asset debit. Show optional net exposure separately. Never subtract gross and allocations together.
- Include posted and reversed GL originals by posting date and their dated contra entries independently. Split AR/AP module, payments, and manual_or_other including opening balances. Preserve existing response totals and expose additive breakdown with source drilldown. Variance = subledger − control. Show manual activity even when offsetting. Never assign it to a party or plug aging. Require explicit reviewed correction for unexplained differences.

Regression using 25 Dec QA balances. MH 472 + 224 + 119 + 20 − 118 = 717. Apply 354 to the first bill net of DN, 224 to the second and 22 to the third on 26 Dec. MH now 97 + 20 = 117, plus KA 590 gives AP 707. A permitted 28 Dec reversal restores 1307. The 25 Dec view stays 1307 and GRNI stays 1520 throughout. Payments never change stock, WAC, PO/GRN matches, billed quantities, returns, sales handoffs or tax snapshots.

## 8. Aging and outstanding contracts

Extend supplier outstanding, invoice/bill detail and lists, AR/AP control reconciliation and customer outstanding using one shared as-of query. Return gross, note components, net applied, residual, available advances and cutoff. Use a consistent database snapshot for totals, rows and GL. Preserve pre-payment responses at historical cutoffs.

GET /api/v1/finance/aging/{ar|ap} with as_of_date, party, branch where supported, bucket and stable date/id cursor. Age original due dates in calendar days. Future due is current, due today through day 30 is 0–30, then 31–60, 61–90 and 91+. Show linked adjustments with the parent, negative residuals separately and missing due dates as exceptions. Sum positive buckets plus signed credits and exceptions to the control subledger. Show filtered subtotal and full authorized control bridge distinctly. No broader totals through restricted filters. CSV uses identical predicates, precision, ordering and spreadsheet formula protection. Index and benchmark full histories.

## 9. Concurrency and atomic commands

Use a single database transaction per financial command. All competing paths including note issue/void, document void, manual GL changes affecting reconciliation, period close and bank close must participate in a documented shared order. Claim command, lock tenant finance settings and periods, account mappings and bank scope, party, affected payment headers, document roots, notes, proposals and journal lines in consistent type/UUID order within each class. Integrate with existing GL numbering locks last after validating actual service order. Redis locks alone cannot protect these invariants.

At READ COMMITTED after waiting, re-read effective totals with fresh statements under the parent locks. Lock the root even when no allocations exist. Serialize note changes on that same root. Require expected_version for draft, posting, payment balance, proposal, each target and statement touched. Use a separate settlement version for immutable targets, initialized logically at zero, incremented for note changes, application, release and void. Compare document version too. Return 409 on stale data and require fresh review. For two attempts at the final 100, first commits, second sees zero and fails even with different keys. For two draws of 70 from 100, remaining 30 cannot cover the second. Reject whole batches on any invalid row.

Recompute payment available and target capacity from locked facts. Require sum(initial) + advance = gross, later draw <= available, each split <= open, undo once, no negative running availability. Recheck stable bank ID uniqueness in DB. Normalize case and whitespace, retain raw evidence. For weak references flag same tenant, direction, party, account, date and amount under lock for documented duplicate review. Do not rely on fuzzy equality as proof.

## 10. Authorization, retries and evidence

- Extend the existing permission catalog with separate receipts and supplier payments read, draft, post, allocate, reverse, settings, aging read/export, bank import, match, finalize and reopen permissions. Require relevant party/document and reconciliation grants for linked detail. Deny by default including read_only. Check active membership and authorization before replay. Return 403 for denied actions and 404 for foreign records.
- Enforce maker versus poster including last editor and proposal author, requester versus reversal approver, importer/matcher versus final reviewer and independent reopen approval. No implicit administrator exception. Record tenant, actor, original maker, role, business date, UTC time, correlation ID, before/after balances, versions, reason and JE/event IDs. Mask bank details and exclude raw files and secrets. Log failed attempts separately from committed financial audit.
- Require Idempotency-Key and expected_version on transitions (creation uses key only). Use core idempotency hashing with operation, resource, normalized decimals, sorted splits, versions and date. Same authorized digest replays committed response before stale checks. Changed body conflicts, in-flight duplicates wait or return retryable conflict. Preserve business uniqueness and durable command lookup after hourly key cleanup.
- Commit number, events, JE/lines, projections, decision, audit, replay result and any outbox together. No intermediate service commits. Roll back on any failure. Retry deadlock or serialization failure from a clean transaction at most three times with jitter and same identity. Resolve unknown commit by lookup first. Validation, closed periods and stale versions require user correction.
- Existing Celery uses late acknowledgments and tenant cleanup with backoff. Keep posting and matching synchronous. For large imports only, dispatch committed outbox work by tenant and import ID. Discovery only enumerates tenants. Use fresh runtime tenant context per attempt, recheck permissions, lock job, dedupe chunks by digest and row, publish validated batch once. Ack after commit. Re-delivery after crash returns completed result. Bound transient retries, record terminal failures for reviewed retry, avoid retrying malformed files. No worker may initiate funds movement.

## 11. Statement lifecycle

1. Establish reviewed opening statement balance, book balance and enumerated prior uncleared lines per mapped bank. Import bounded UTF-8 CSV with explicit date format, debit/credit or signed amount, reference and stable ID if available. Normalize inflow positive and outflow negative from the organization's perspective. Reject ambiguous sign, both sides populated, invalid dates, wrong currency, bad precision, unsafe size, overlapping periods and broken continuity. Stage privately, validate all rows and require opening + signed movements = closing before publication.
2. Block identical bytes and repeated stable account transaction IDs across imports. Flag normalized booking date, signed amount and reference collisions even across reordered files. Preserve identical legitimate rows by occurrence with evidence and reviewer decision. Reject unresolved duplicates before accepting totals. Supersede a bad unfinalized batch with linked history after releasing matches.
3. Compare posted bank GL lines including reversals, debit positive, credit negative, through cutoff, including earlier outstanding items. Prefer unique exact ID, amount, sign and account, then exact normalized reference and amount within three calendar days. Suggest only. Require human confirmation and evidence for ambiguous or delayed references. Allow one-to-one and exact one-to-many or many-to-one groups within account under locks. No reused line, tolerance, partial consumption or silent netting. Manual bank JEs remain visible with provenance.
4. Lifecycle staged → validated → in review → finalized. Leave unexplained deposits, charges and missing entries in a work queue. Record legitimate missing books separately through approved workflows then rematch. Carry documented uncleared book entries to next period. Require all statement lines explained, no pending decisions and zero difference. Example book 1050 minus uncleared receipt 100 plus uncleared outgoing 50 = statement 1000. Snapshot equation, line IDs, approver and timestamp. A match changes clearing status only.
5. Freeze finalized coverage against retroactive GL edits, new entries and unmatches. Reopen latest first with permission, reason and independent review, preserving earlier snapshots. Release links atomically, correct, rerun continuity and finalize again. Financial period locks still apply. Distinguish historical statement membership from today's match state.

## 12. API and frontend

Under /api/v1/finance propose GET/POST /payments, GET/PATCH /payments/{id}, POST actions submit, reject, cancel, post, allocations, unapply and reverse. Review pending actions via /payment-proposals/{id}/approve or reject. Provide GET /open-items, /customers/{id}/outstanding and existing supplier path. Add /bank-statements import/preview, lines, candidates, matches, release, finalize and reopen plus account settings. Return decimal strings, ISO dates, versions, structured field errors, stable pagination and links. Use 422 for invalid money and 409 for conflicts including duplicate references. Additive schemas and generated TypeScript require review before switching consumers.

Finance navigation exposes /finance/payments with Receipts and Supplier Payments tabs, /finance/payments/new, /finance/payments/[id], /finance/aging, /finance/bank-reconciliation and /finance/bank-reconciliation/[id]. Add settings mappings and links from invoice, bill, customer, supplier and /finance/reconciliation. Preserve existing permissions on historical views. Gate new actions independently on server and client.

Show account, party, evidence, amount, date, method, split table with due, notes, paid, open, apply and remaining, advance confirmation and server preview. Retain selections across every page including >20 targets. Disable duplicate submits and retain keys on network retry. Refresh stale rows for explicit review. Display correction chain and matched locks. Aging supports party drilldown, cutoff, buckets, CSV and GL variance. Bank workspace shows import errors by row, two selectable lists, group difference, outstanding items and signed close summary. Clear tenant-specific caches and selections on switch. Provide keyboard dialogs, focus return, mobile cards and permission-safe empty/error states.

## 13. Verification required per slice

| Layer | Required proof |
|---|---|
| Unit | Independently assert section 6 legs and balances, note signs, exact scale and cent boundaries, duplicate normalization, date boundaries 0/30/31/60/61/90/91, void day, leap year and bank signs |
| API | Both directions and every transition including rejected drafts, same user denial, forged tenant/party, missing grants, locked FY, mismatched currency, stale versions, replay after expiry, full and partial release history and manual variance |
| Live PostgreSQL | Disposable guarded empty and populated 0020 upgrades, non-owner app_runtime, missing tenant, wrong composite FK, direct tamper, sealed lines, unique reversals, legacy snapshots, control and advance ties, unchanged 3D-2a/2b evidence and query plans |
| Concurrent sessions | Barrier synchronized same key, distinct keys same reference, last cent on same bill/invoice, shared advance across documents, opposite split order, notes/void versus apply, reverse versus match, simultaneous import, close versus post. Assert exact committed rows, no double journal, no lost balance |
| Failure injection | Fail after numbering, first split, JE, audit, replay write and before commit. Verify no partial data. Drop response after commit and retry. Exercise deadlock, Redis outage, worker death before/after commit, repeated chunk and permission revocation |
| Bank | Reordered duplicate file, same-day twins, opening discrepancy, grouped amounts, unresolved fee, late clearance, released link reuse, reversal pair, consecutive closes, reopen ordering and frozen cutoff |
| Contracts and UI | Diff OpenAPI, regenerate TS, strict typecheck, lint, Jest and production build. Assert old response compatibility, string precision, CSV parity, stale preview, tenant cache isolation and read-only access |
| Live Chromium | Isolated PostgreSQL and Redis with real API and production Next build, two tenants, maker, poster, reviewer and denied viewer. Run both themes at 1920/1440/1280/390, >20 targets, keyboard/Escape, 44 px controls, no overflow, direct URL denial, screenshots, console and network diagnostics, UI versus JE and CSV arithmetic |

Require exact decimal equality, no unexplained variance on clean fixtures and intentional manual variance visible. Record actual commands, revisions, skips, environment exceptions and CI jobs in each acceptance report.

## 14. Migration, decisions and stop gate

Start from 0020 after rechecking the single head. Use additive Alembic revisions per slice. Preflight existing nonzero paid fields, orphan links, historical credits, manual control balances and mapping collisions. Block affected activation for investigation. Install constraints, indexes, triggers, grants and policies before exposure. Add tenant permission catalog backfill, explicit grants and readiness probes. Verify fresh and existing organizations. Enable per tenant after signed opening ties and snapshot comparisons. No synthetic settlements, edits to old migrations or historical JE rewrites. Disable writes on rollback, retain readable history and forward-fix populated schemas. Allow downgrade only on empty new tables with proven compatibility. Prevent old writers bypassing settlement guards during rollout or rollback.

| Blocking decision before relevant slice | Recommended default and risk |
|---|---|
| Control and advance mappings, legacy manual balances | Approve dedicated leaves and opening bridge before first post. Mixed balances obscure party liabilities |
| Derived paid contract and dated corrections | Approve derived reads, separate settlement versions and dependent void guards. Stored current totals can corrupt prior reports |
| Credit handling and aging | Approve parent due date, separate credits, explicit unapply before reducing paid items. Avoid hiding negative balances |
| Duplicate identity and roles | Require bank evidence or voucher and two users. Weak references require review. Small tenants may lack a second approver |
| Period policy and reversals | Default to open original period where supported. Require finance approval of later-period correction rules and backdating limits |
| Bank opening, CSV profile, retention and close | Approve first balance, secure file retention, exact matches and independent sign-off. Gaps invalidate subsequent closes |
| Accounting and adoption | Obtain qualified CA validation of advances, tax implications and corrections. Maintain Delivery/COGS gate and unsupported RCM blocks |

Defer FX, bank feeds, payment initiation, auto-clearing, cheque transit, cross-party netting, discounts, write-offs, tolerance adjustments, refunds, chargebacks, withholding, statutory filings, RCM, Delivery/COGS and unrelated AP draft line editing. No statutory assurance. Stop at planning review.
