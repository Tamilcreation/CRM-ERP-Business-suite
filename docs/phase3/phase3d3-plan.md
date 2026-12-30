# Phase 3D-3 | Receipts, supplier payments, aging and bank reconciliation

**Status: Phase 3D-3a DONE; Phase 3D-3b DONE (live Chromium QA PASS); Phase 3D-3c `BACKEND COMPLETE, FRONTEND PENDING, LIVE BROWSER QA PENDING`** (3D-3a live QA [CI 52345712707](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52345712707), [Phase 3D-3a Live QA Report](../qa/phase3d3a-live-qa-report.md); 3D-3b backend `0e76366`–`69437d5` [CI 52363069505](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52363069505), frontend `5ac9c22`–`daa7a27` [CI 52550433146](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52550433146), live QA [CI 52562022163](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52562022163), [Phase 3D-3b Live QA Report](../qa/phase3d3b-live-qa-report.md), banner closure `f6db87a` [CI 52565429487](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52565429487), migration `20261228_0022_supplier_payments`; 3D-3c backend `8cfca18`–`37bee52` [CI 52593589692](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52593589692) — 3/3 green, zero new migrations, 6 `/api/v1/finance/reports/{ar,ap}-aging*` endpoints, 4 Admin-only `AGING_3D3C_PERMISSIONS`). Bank reconciliation (`3D-3d`), `3D-3c` frontend, and `3D-3c` live browser QA remain NOT started. **Qualified CA review** and **Delivery/COGS** adoption gates remain mandatory before real business adoption; no production accounting compliance claim is made.

## 1. Baseline and constraints

Accepted main at 0c5e9b8cdf98e6a3c6c3fb75cefd28db6d462ccf. All three jobs passed in [CI 51788248353](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/51788248353). Offline Alembic heads returned 20261222_0020 (single repository head). The [live QA report](../qa/phase3d2b-live-qa-report.md) records that revision on disposable PostgreSQL. The latest acceptance supersedes older roadmap rows in [project status](../PROJECT_STATUS.md).

Read together with [inventory and roadmap](phase3-plan.md), [procurement](phase3b-plan.md), [GL](phase3c-plan.md), [AR and 3D split](phase3d-plan.md) and [inventory GL and AP amendments](phase3d2-plan.md). Carry forward A3/A22 effective dates, B1 buyer signs, B1–B10 protections, GRNI Option 1 and existing cutover boundaries. Settlement records money already moved. It confers no authority to move funds. Single organization functional currency only. Qualified CA review and Delivery/COGS adoption gates continue.

The accepted planning baseline is 34727e6. The lock review below is static. Live concurrency validation remains an implementation gate.

## 2. Approved delivery order

| Slice | Vertical scope | Acceptance gate |
|---|---|---|
| 3D-3a | Shared account setup, payment ledger, customer receipts, initial and later allocations, advances, corrections, AR reads and UI | Partial, split, reversal and historical AR tie out under contention |
| 3D-3b | Supplier disbursement records using the same engine, bill allocations, supplier advances, AP reads and UI | Buyer note signs, RTS and unchanged GRNI proven with accepted fixtures |
| 3D-3c | Both aging reports, open-item drilldown, control bridges and CSV | Every bucket and exception reproducible at historical dates |
| 3D-3d | Manual CSV import, matching, statement close and reopen | Duplicate import, outstanding items and consecutive statements proven |

Each slice includes permissions, generated contracts, rollback tests, live evidence and green CI before acceptance. Ship allocation and reversal with each direction. Delay exposure of AP writes until all bill and note guards are active. Bank matching consumes existing GL activity independently of invoice settlement.

## 3. Operator workflows

1. Select organization, direction, CRM account or procurement supplier and mapped account. Record effective date, method, amount, external evidence and optional memo. Save draft, edit with version, submit for independent review. Drafts reserve nothing. Reject with reason to edit, invalidate submission on change or cancel an unposted draft. Assign tenant/FY receipt or payment number on posting only.
2. Load all eligible issued invoices or posted bills for that party with dated notes, previous applications and remaining capacity. Select full balance to settle exactly, enter less to leave partial, or split across distinct rows. Validate each row and sum server-side. Require explicit confirmation of any remainder. Show journal and resulting balances. Poster checks actual movement and posts atomically. Return linked journals, applications and available advance.
3. For an advance select no rows. For excess apply only the amount due and hold the rest for that party. Later select an available payment and one or more documents, submit a dated application for review and post the reclassification. Never silently spread a credit across parties or infer a refund. A mistaken split requires an exact linked unapplication then a fresh allocation.
4. For a duplicate warning inspect existing reference, amount, date and evidence. Replay a lost response with its original key. Block a reused hard identity. If the bank actually moved money twice, require two distinct verified movement IDs and independent review, hold excess as advance. Correct a duplicate book entry with reversal. Keep a genuine subsequent return of funds pending a separately approved refund workflow.
5. Require reason, evidence, fresh versions and independent approval. For an incorrect split release the entire individual allocation to advance, then create a new allocation for the desired amount. Other rows stay applied. For cancellation unwind all active rows newest first and reverse the gross movement once in one transaction (section 6). Block matched movements until authorized release subject to finalized coverage in section 11. Preserve number and duplicate evidence.

## 4. Tenant data model

Proposed PostgreSQL relations. Every business row has tenant_id, UUID id, UNIQUE(tenant_id,id), creation timestamp and actor. All parent references below include tenant_id on both sides with restrictive deletes, including mappings, GL entries/lines, documents, parties, evidence and reversal links. Reference tenant membership for actors using the existing membership key. Derive tenant from authenticated context. Enable and FORCE RLS with USING and WITH CHECK tenant_id = current_app_tenant_id() on every new tenant table including staging, command and link tables. No runtime bypass. Test missing context and cross-tenant direct SQL.

| Proposed relation | Required content and constraints |
|---|---|
| fin_payment_accounts | Active cash/bank GL leaf, method allowlist, masked label, currency, version, effective range, unique tenant GL mapping. Versioned control/deposit/prepayment settings with posting snapshots |
| fin_payments | Direction, exactly one crm_account_id or supplier_id per direction, mapping, currency, positive gross, posting date, method, original and normalized reference, evidence ID, maker, status, version and unique tenant number. One tenant-scoped movement claim per posted payment across both directions (section 4.1) |
| fin_payment_events | Immutable post, apply, unapply or reverse batch with payment FK, effective date, signed advance delta, actor, reason, mapping snapshot, command and unique JE link for each financial event, monotone payment sequence and immutable batch ID. One initial post and at most one full reversal per payment via partial unique indexes |
| fin_payment_allocations | Event FK, exactly one invoice_id or bill_id, positive amount, optional original allocation FK for exact undo. One row per apply or unapply event. Unique target per application batch, unique undo per original. Initial rows each have an apply event in the posting batch |
| fin_payment_proposals and lines | Versioned pending splits and corrections, typed target FKs, captured versions, submitter, decision and reason. One execution per proposal |
| fin_bank_statements and lines | Bank mapping, period, opening/closing, currency, file digest, status/version. Line number, booking/value dates, signed nonzero amount, raw reference, normalized identity and review state. Unique account/file digest and statement/line number within tenant |
| fin_bank_matches and links | Review group, statement, decision metadata, typed statement-line and journal-line children, exact amounts and release records. Unique active ownership of each side across statements |
| fin_payment_commands | Actor, operation, key, canonical digest, result and durable business event identity. Unique tenant/actor/operation/key |

Index tenant first for party/date, both target/date paths via event join, payment events, statement account/date and unmatched references. Use composite child keys to bind lines to their statement and events to payment. Enforce same party, direction, currency, target status, linked original amount and account under locks with deferred constraint checks for cross-row totals. Reject direct updates/deletes of posted facts and child inserts into sealed batches. Keep mutable review/version state separate from sealed facts. Restrict writes to validated transitions. Preserve existing GL and document immutability triggers.

### 4.1. Movement and release constraints

Create fin_bank_movements with one permanent UNIQUE(tenant_id, physical_bank_account_id, canonical_transaction_id). Use one verified account root across mapping versions, statement imports, method aliases and both directions. Canonicalize stable bank-issued IDs per approved account format, preserving meaningful case and zeros. Exclude direction, party, amount, date, channel and command key from uniqueness. Composite tenant FKs link the statement observation and the single payment claim to the same movement. Allow statement-first or payment-first arrival. A second payment claim returns 409 even after reversal. Correct misclassification through reviewed correction history on the same identity. A real bank return requires its own movement ID. Keep voucher uniqueness for cash.

A free-text reference, reused UTR or fingerprint alone is weak evidence. Serialize candidate review by tenant and physical account across directions. Flag normalized reference reuse or same absolute amount and booking date, show party/sign discrepancies and require independent documented review. No unique constraint on fuzzy fields. Require a verified distinct movement identity before bank posting, hold unresolved weak-only submissions for statement/evidence review. A reviewer cannot override a hard collision.

For an apply require original_id null. For unapply require original_id referencing an apply in the same tenant/payment via composite FK, unique (tenant_id, original_id) where present. Enforce identical typed target, party, currency and full positive amount with a locked constraint trigger. Reject partial amounts, undo of undo and repeated undo. Use event kind for sign. A new application gets fresh IDs and rechecks capacity.

### 4.2. Durable batch links

Require a tenant-scoped command-to-batch FK and one-to-many batch-to-event links. Store the ordered event and JE list as the replay result. Enforce same tenant, payment and batch on initial applications, exactly one post event in a posting batch and a single terminal R in a cancellation batch. Uniqueness for inverse links includes tenant_id. All new movement, guard, snapshot, sequence and inverse relations inherit section 4 protections.

## 5. Cash, dates and precision

Resolve active, postable leaf IDs by tenant configuration and validate type/subtype each time. Template candidates are 1110 cash, 1120 bank, 1200 AR and 2100 AP. Use existing control settings. Prefer dedicated liability under customer deposits (2400) and dedicated supplier advance asset under prepaid (1400), after chart review. Avoid mixing deferred revenue or ordinary expenses into advance balances. Reject missing, shared across incompatible roles, inactive, group or remapped historical IDs. Reserve new advance leaves from manual use. Reconcile bank accounts individually.

Cash requires a unique voucher. Transfer and UPI require a bank movement reference. Record cleared amounts only. Reject cross-currency documents, accounts, files and payloads. Freeze currency while history exists. Use Decimal and NUMERIC(18,2), finite positive money strings, reject excess scale before DB coercion, overflow and floats. Use signed amounts only for defined deltas and statement flows. Consume posted rounded grand totals exactly. No fresh GST, PPV, invoice rounding or balancing penny.

Use organization business dates, reject future dates and closed/locked periods. Validate fiscal year and period again under lock for every posting, application and correction. Require date at least the latest participating document, payment, note and dependent event date. Serialize same-day changes by sequence. Reject backdating across later dependencies or finalized bank cutoffs. Keep original fiscal snapshots. Use the section 6 system inverse with established GL fiscal validation, block unsupported cross-period corrections pending policy approval.

## 6. Independent journal checks

INR, separate examples. Each row below is one JE per event or per indicated target. Use source_module payments and unique source_type, event UUID and source_event. Snapshot the original accounts and line identities. Posting commits the gross event P plus zero or more independent initial applications A atomically. Later applications use exactly the same A journal. Only P touches cash or bank on the forward path.

| Event | Debit | Credit | Independent check |
|---|---|---|---|
| Receipt P | Bank 900 | Customer advances 900 | 900 available |
| Initial A1 | Customer advances 600 | AR 600 | Invoice 600 closed, advance 300 |
| Initial A2 | Customer advances 250 | AR 250 | Invoice 500 open 250, advance 50 |
| Later A3 | Customer advances 50 | AR 50 | Open 200, advance 0 |
| U3 reverses A3 | AR 50 | Customer advances 50 | Open 250, advance 50 |
| U2 reverses A2 | AR 250 | Customer advances 250 | Open 500, advance 300 |
| U1 reverses A1 | AR 600 | Customer advances 600 | Open 1100 total, advance 900 |
| R reverses P | Customer advances 900 | Bank 900 | Bank and advance net zero |
| Supplier P | Supplier advances 800 | Bank 800 | Available 800 |
| Initial A1 | AP 717 | Supplier advances 717 | Due zero, available 83 |
| Later A2 on bill 100 | AP 60 | Supplier advances 60 | Due 40, available 23 |
| U2 reverses A2 | Supplier advances 60 | AP 60 | Due 100, available 83 |
| U1 reverses A1 | Supplier advances 717 | AP 717 | Due 817, available 800 |
| R reverses P | Bank 800 | Supplier advances 800 | Bank and advance net zero |

Full cash receipt 472 posts Dr Cash 472 / Cr Customer advances 472 then Dr Customer advances 472 / Cr AR 472. A standalone advance stops after P. To keep 150 of A2 on the receipt after U3 and U2, post A4 for 150, leaving 350 due and 150 available. Final cancellation then pairs U4 with A4 and U1 with A1 before R. Skip A2 and A3 because their inverses already exist.

For each U copy the corresponding A lines with debit/credit exchanged exactly, original dimensions preserved and a unique tenant-scoped inverse link. For R invert P alone. Use immutable system JE pairs with a typed original-event FK and unique original JE reference in the payment ledger. Retain native reciprocal linkage where supported. The existing generic reversal rejects reversal of a reversal. Prohibit generic mutation/reversal of payment JEs and any inverse of U or R. Reapplication always creates a new A. At final reversal verify all A paired and available equals gross before R, then seal the payment. A preparatory U already committed stays effective. Any failure inside the final batch rolls back that entire batch.

Proof for gross G and direction sign s (+1 receipt, -1 supplier). Only P contributes sG and only R contributes -sG. Unique P and unique R per payment plus unique event-to-JE linkage limit the inverse cash leg to one. All A/U pairs sum to zero by target, including initial splits. After R the bank delta and advance are both zero. Matching creates no journal.

## 7. Open items and historical reconciliation

Use dated events as authority. Keep existing amount_paid storage at zero and derive API paid fields from net applications, subject to contract sign-off. Replace zero-only void guards in both services with locked event checks. Never mutate issued/posted snapshots. Preserve existing issue/post and void status semantics, exports and audit trails. Show settlement state separately. Reject voids crossing any active settlement or dated dependency, including backdated voids before an undo. Keep original note, quantity, RTS and void constraints.

At cutoff D include effective documents dated through D with void_date null or greater than D. Include applied amounts through D less only undos effective through D. Aggregate by original document before joining to avoid multiplying notes. Standalone excess credit stays visible as a signed credit. Block new reducing notes that would consume paid capacity until unapplication. Preserve previously valid historical credits. Increasing notes reopen capacity.

- AR = invoice + linked debit − linked credit − net applied receipts. Compare with debit minus credit on 1200.
- AP = bill + linked credit − linked debit − net applied payments. Compare with credit minus debit on 2100.
- Advance = gross effective money less active allocations, zero after full reversal. Reconcile separately by liability credit or asset debit. Show optional net exposure separately. Never subtract gross and allocations together.
- Include posted and reversed GL originals by posting date and their dated contra entries independently. Split AR/AP module, payments, and manual_or_other including opening balances. Preserve existing response totals and expose additive breakdown with source drilldown. Variance = subledger − control. Show manual activity even when offsetting. Never assign it to a party or plug aging. Require explicit reviewed correction for unexplained differences.

Regression using 25 Dec QA balances. MH 472 + 224 + 119 + 20 − 118 = 717. Apply 354 to the first bill net of DN, 224 to the second and 22 to the third on 26 Dec. MH now 97 + 20 = 117, plus KA 590 gives AP 707. A permitted 28 Dec reversal restores 1307. The 25 Dec view stays 1307 and GRNI stays 1520 throughout. Payments never change stock, WAC, PO/GRN matches, billed quantities, returns, sales handoffs or tax snapshots.

### 7.1. As-of rules

Use organization-local effective date inclusive through end of D. Exclude drafts, pending proposals and failed commands. Read a consistent committed snapshot. Replay by effective date then immutable sequence under payment and document root locks, with a shared ordered sequence per affected root and batch ordinal P before initial A, U before replacement A, all remaining U before R. No visibility between entries of one atomic command. Ignore the current reversed flag for earlier dates. A dated GL inverse affects its own date only. Same-day post and reversal net to zero at day end with both events available for audit. For same-day notes or voids preserve existing dated inclusion and use the locked dependency order to validate each transition.

For each cutoff compute active applications as A less U, gross as P less R and advance as gross minus active applications. Aggregate signed linked notes once. Keep negative document credits in the signed party total independently of unused advances, with zero allocatable capacity. A later credit void restores capacity from its own date. An unapplied receipt or payment affects only advances. Later open-period corrections never erase earlier cash, bucket or credit history.

Example invoice 100 due D1. D1 receive 150 and apply 80, leaving due 20 and advance 70. D2 release 80 then apply 50, leaving due 50 and advance 100 at close. D3 release 50 and reverse 150, leaving due 100 and advance zero. D1 and D2 reruns retain their respective values. A separate historical invoice 40 with effective credit 55 contributes -15 until the credit is voided, then +40. Apply the same signed test to a bill with buyer debit 55. Preserve finalized report snapshots separately from recomputed as-of views.

## 8. Aging and outstanding contracts

Extend supplier outstanding, invoice/bill detail and lists, AR/AP control reconciliation and customer outstanding using one shared as-of query. Return gross, note components, net applied, residual, available advances and cutoff. Use a consistent database snapshot for totals, rows and GL. Preserve pre-payment responses at historical cutoffs.

GET /api/v1/finance/aging/{ar|ap} with as_of_date, party, branch where supported, bucket and stable date/id cursor. Age original due dates in calendar days. Future due is current, due today through day 30 is 0–30, then 31–60, 61–90 and 91+. Show linked adjustments with the parent, negative residuals separately and missing due dates as exceptions. Sum positive buckets plus signed credits and exceptions to the control subledger. Show filtered subtotal and full authorized control bridge distinctly. No broader totals through restricted filters. CSV uses identical predicates, precision, ordering and spreadsheet formula protection. Index and benchmark full histories.

## 9. Concurrency and atomic commands

### 9.1. Static lock review at accepted runtime

Paths relative to backend/app/modules. Arrows show relevant acquisition subsequences, omitting unlocked discovery and repeated shared reads. These services do not share one universal order.

| Existing path | Observed order |
|---|---|
| finance/posting_service.py post_journal_entry and reverse_journal_entry | Idempotency ? settings shared ? FY then period shared ? GL accounts shared by ID ? JE header exclusive ? line locks on posting or original read and finance number on reversal |
| Same file post_system_journal_entry and finance/journals_service.py lock_and_validate_journal_lines | Settings shared ? FY/period shared ? sorted GL accounts shared ? finance number ? new entry. Draft update can lock accounts before header. Draft delete locks header |
| ar/invoices_service.py issue_invoice and void_invoice | Issue takes settings, branch/party, optional sales order and lines, invoice and lines, FY/period, posting accounts, system JE then AR number. Void takes optional order then invoice before fiscal validation and reciprocal original JE lock/number |
| ap/bills_service.py post_bill and void_bill | Post takes settings, supplier, optional PO/lines and receipt dependencies, bill, fiscal locks, accounts, AP number then system JE. Void takes settings, relevant GRNs and lines before bill, period and reciprocal system posting |
| ar/notes_service.py issue_note and ap/notes_service.py post_ap_note | Parent before note and fiscal locks. AR locks invoice lines and numbers after GL. AP validates bill dependencies and numbers before GL. Both void_note and void_ap_note currently lock note before fiscal checks without first locking the parent |
| finance/periods_service.py _load_period_and_fy_for_update | FY before period exclusive. Keep this order against the shared posting checks |

### 9.2. Required integration order

One transaction per command. Replace the earlier periods-first settlement proposal. Claim idempotency, take shared organization settings and direction gate, then payment-only mapping/identity claims, party if needed, sorted payment headers and proposals, sorted invoice or bill roots, child rows and notes, FY then period, sorted GL accounts, existing JE headers and lines when needed, then payment-specific sequence and system posting. Acquire by tenant/type/UUID within each class. Pre-read immutable parent IDs and revalidate under lock. Payment-only locks must never be requested from document, GL or close paths. Settlement must never go back for SO, PO or GRN locks after a document lock. Keep those upstream locks in existing document flows. Acquire the full union of batch targets before touching journals or numbering.

Before enabling each direction, add parent-first locking to both relevant note creation/issue and void paths including pre-read and revalidation on void. Guard invoice/bill void at the existing root lock. Do not introduce GL-to-document callbacks. Keep AR and AP counters distinct and preserve their observed relative placement. Use one shared bank cutoff protocol (section 11) before any locks on participating writes. If pre-reading reveals a different bank set after locking, abort and restart. Close holds no document locks and never waits for a party while holding fiscal locks. Recheck helper ordering whenever hooks change. Static inspection identifies conflicts. Require two-session live traces of these paths and bounded retry before activation.

At READ COMMITTED after waiting, re-read effective totals with fresh statements under the parent locks. Lock the root even when no allocations exist. Serialize note changes on that same root. Require expected_version for draft, posting, payment balance, proposal, each target and statement touched. Use a separate settlement version for immutable targets, initialized logically at zero, incremented for note changes, application, release and void. Compare document version too. Return 409 on stale data and require fresh review. For two attempts at the final 100, first commits, second sees zero and fails even with different keys. For two draws of 70 from 100, remaining 30 cannot cover the second. Reject whole batches on any invalid row.

Recompute payment available and target capacity from locked facts. Require sum(initial) + advance = gross, later draw <= available, each split <= open, undo once, no negative running availability. Recheck section 4.1 identity and warnings under lock at approval and posting. A concurrent winner invalidates a stale warning review.

## 10. Authorization, retries and evidence

- Extend the existing permission catalog with separate receipts and supplier payments read, draft, post, allocate, reverse, settings, aging read/export, bank import, match, finalize and reopen permissions. Require relevant party/document and reconciliation grants for linked detail. Deny by default including read_only. Check active membership and authorization before replay. Return 403 for denied actions and 404 for foreign records.
- Enforce maker versus poster including last editor and proposal author, requester versus reversal approver, importer/matcher versus final reviewer and independent reopen approval. No implicit administrator exception. Record tenant, actor, original maker, role, business date, UTC time, correlation ID, before/after balances, versions, reason and JE/event IDs. Mask bank details and exclude raw files and secrets. Log failed attempts separately from committed financial audit.
- Require Idempotency-Key and expected_version on transitions (creation uses key only). Use core idempotency hashing with operation, resource, normalized decimals, sorted splits, versions and date. Same authorized digest replays committed response before stale checks. Changed body conflicts, in-flight duplicates wait or return retryable conflict. Preserve business uniqueness and durable command lookup after hourly key cleanup.
- Commit number, events, JE/lines, projections, decision, audit, replay result and any outbox together. No intermediate service commits. Roll back on any failure. Retry deadlock or serialization failure from a clean transaction at most three times with jitter and same identity. Resolve unknown commit by lookup first. Validation, closed periods and stale versions require user correction.
- Existing Celery uses late acknowledgments and tenant cleanup with backoff. Keep posting and matching synchronous. For large imports only, dispatch committed outbox work by tenant and import ID. Discovery only enumerates tenants. Use fresh runtime tenant context per attempt, recheck permissions, lock job, dedupe chunks by digest and row, publish validated batch once. Ack after commit. Re-delivery after crash returns completed result. Bound transient retries, record terminal failures for reviewed retry, avoid retrying malformed files. No worker may initiate funds movement.

### 10.1. Independent release gates

Default tenant switches receipts_enabled and supplier_payments_enabled off independently. Require an approved opening bridge, correct advance/control mappings, single functional currency, FORCE RLS, catalog readiness, root guards and signed direction-specific QA before enabling each. Require separate receipts:* and supplier_payments:* grants for read, create/edit, submit, post, allocate, unapply, approve, reverse and export. No cross-direction inheritance, including administrators, mixed lists, bulk requests, replay, workers and direct routes. Resolve direction from the stored payment and reject edits that change it. Gate approval and commit again after any flag change. Disablement freezes writes while preserving authorized historical reads. Keep aging and bank permissions distinct. Bank reviewers need the applicable payment grant to drill into payment detail.

## 11. Statement lifecycle

1. Establish reviewed opening statement balance, book balance and enumerated prior uncleared lines per mapped bank. Import bounded UTF-8 CSV with explicit date format, debit/credit or signed amount, reference and stable ID if available. Normalize inflow positive and outflow negative from the organization's perspective. Reject ambiguous sign, both sides populated, invalid dates, wrong currency, bad precision, unsafe size, overlapping periods and broken continuity. Stage privately, validate all rows and require opening + signed movements = closing before publication.
2. Block identical bytes and repeated stable account transaction IDs across imports. Flag normalized booking date, signed amount and reference collisions even across reordered files. Preserve identical legitimate rows by occurrence with evidence and reviewer decision. Reject unresolved duplicates before accepting totals. Supersede a bad unfinalized batch with linked history after releasing matches.
3. Compare posted bank GL lines including reversals, debit positive, credit negative, through cutoff, including earlier outstanding items. Prefer unique exact ID, amount, sign and account, then exact normalized reference and amount within three calendar days. Suggest only. Require human confirmation and evidence for ambiguous or delayed references. Allow one-to-one and exact one-to-many or many-to-one groups within account under locks. No reused line, tolerance, partial consumption or silent netting. Manual bank JEs remain visible with provenance.
4. Lifecycle staged → validated → in review → finalized. Leave unexplained deposits, charges and missing entries in a work queue. Record legitimate missing books separately through approved workflows then rematch. Carry documented uncleared book entries to next period. Require all statement lines explained, no pending decisions and zero difference. Example book 1050 minus uncleared receipt 100 plus uncleared outgoing 50 = statement 1000. Snapshot equation, line IDs, approver and timestamp. A match changes clearing status only.
5. Freeze finalized coverage against retroactive GL edits, new entries and unmatches. Reopen latest first with permission, reason and independent review, preserving earlier snapshots. Release links atomically, correct, rerun continuity and finalize again. Financial period locks still apply. Distinguish historical statement membership from today's match state.

### 11.1. Finalized coverage is a GL invariant

Maintain a durable tenant/physical-account guard with coverage through date and version plus historical GL mappings. Create it before account activation. Protect all bank leaves including alternate mappings. Acquire a transaction-scoped shared tenant bank-write fence immediately after command claim and before service locks for all potential GL writers, including nested upstream callers. Finalize, reopen and bank mapping changes take the same fence exclusively first. Resolve affected accounts from both old and proposed persisted lines, lock guard rows in stable order and recheck after waiting. Finalize rereads committed activity and match ownership before advancing coverage in the same transaction. A writer winning first must appear in the close. A close winning first rejects the late writer. Avoid upgrading a shared fence in place.

Enforce for manual, opening balance, generic post, generic reverse, payment post/cancel, AR/AP and inventory system postings, imports, adjustments, background and future writers. Cover draft promotion, date/account edits, direct posted header/line inserts, updates and deletes, remapping and status changes with database-level tenant-aware enforcement as a backstop. Fail closed for missing guards on covered accounts. Check the prospective effective bank posting date <= finalized through even when the statement line is unmatched or the period remains open. Restrict draft edits that could change covered posted facts. Exclude purely non-bank A/U from cash cutoff checks.

An authorized later open-date inverse may append a new bank line only if the original dated contribution and finalized links are preserved. Block any path that changes a frozen original's economic effect or requires releasing a frozen match until controlled reopen. Include reversed originals at original dates. Never erase them by filtering on today's status. Disallow generic bypass of module-owned entries.

Store append-only statement revisions with signed line values, opening and closing totals, mapping and cutoff, GL IDs and amounts, outstanding carry, matches, digest and reviewer. Reopen latest first, supersede by linked revision, restore preceding active cutoff under the fence and require continuity before refinalizing. Original snapshots remain queryable byte-for-byte. Retain independent fiscal locks.

## 12. API and frontend

Under /api/v1/finance propose GET/POST /payments, GET/PATCH /payments/{id}, POST actions submit, reject, cancel, post, allocations and reverse. POST /payments/{id}/allocations/{allocation_id}/unapply takes reason, effective date and expected versions with idempotency key. Reject any amount or partial flag with 422. Derive the full row amount from the original, return 409 on a second independent undo. Display a full-release confirmation and a separate new allocation action. Review pending actions via /payment-proposals/{id}/approve or reject. Provide GET /open-items, /customers/{id}/outstanding and existing supplier path. Add /bank-statements import/preview, lines, candidates, matches, release, finalize and reopen plus account settings. Return decimal strings, ISO dates, versions, structured field errors, stable pagination and links. Use 422 for invalid money and 409 for conflicts including hard identity collisions. Additive schemas and generated TypeScript require review before switching consumers.

Finance navigation exposes /finance/payments with Receipts and Supplier Payments tabs, /finance/payments/new, /finance/payments/[id], /finance/aging, /finance/bank-reconciliation and /finance/bank-reconciliation/[id]. Add settings mappings and links from invoice, bill, customer, supplier and /finance/reconciliation. Preserve existing permissions on historical views. Gate new actions independently on server and client.

Show account, party, evidence, amount, date, method, split table with due, notes, paid, open, apply and remaining, advance confirmation and server preview. Retain selections across every page including >20 targets. Disable duplicate submits and retain keys on network retry. Refresh stale rows for explicit review. Display correction chain and matched locks. Aging supports party drilldown, cutoff, buckets, CSV and GL variance. Bank workspace shows import errors by row, two selectable lists, group difference, outstanding items and signed close summary. Clear tenant-specific caches and selections on switch. Provide keyboard dialogs, focus return, mobile cards and permission-safe empty/error states.

## 13. Verification required per slice

| Layer | Required proof |
|---|---|
| Unit | Independently assert section 6 legs and balances, note signs, exact scale and cent boundaries, duplicate normalization, date boundaries 0/30/31/60/61/90/91, void day, leap year and bank signs |
| API | Both directions and every transition including rejected drafts, same user denial, forged tenant/party, missing grants, locked FY, mismatched currency, stale versions, replay after expiry, full release, rejected partial release, replacement history and manual variance |
| Live PostgreSQL | Disposable guarded empty and populated 0020 upgrades, non-owner app_runtime, missing tenant, wrong composite FK, direct tamper, sealed lines, unique reversals, legacy snapshots, control and advance ties, unchanged 3D-2a/2b evidence and query plans |
| Concurrent sessions | Barrier synchronized same key, distinct keys same reference, last cent on same bill/invoice, shared advance across documents, opposite split order, notes/void versus apply, reverse versus match, simultaneous import, close versus post. Assert exact committed rows, no double journal, no lost balance |
| Failure injection | Fail after numbering, first split, JE, audit, replay write and before commit. Verify no partial data. Drop response after commit and retry. Exercise deadlock, Redis outage, worker death before/after commit, repeated chunk and permission revocation |
| Bank | Reordered duplicate file, same-day twins, opening discrepancy, grouped amounts, unresolved fee, late clearance, released link reuse, reversal pair, consecutive closes, reopen ordering and frozen cutoff |
| Contracts and UI | Diff OpenAPI, regenerate TS, strict typecheck, lint, Jest and production build. Assert old response compatibility, string precision, CSV parity, stale preview, tenant cache isolation and read-only access |
| Live Chromium | Isolated PostgreSQL and Redis with real API and production Next build, two tenants, maker, poster, reviewer and denied viewer. Run both themes at 1920/1440/1280/390, >20 targets, keyboard/Escape, 44 px controls, no overflow, direct URL denial, screenshots, console and network diagnostics, UI versus JE and CSV arithmetic |

Require exact decimal equality, no unexplained variance on clean fixtures and intentional manual variance visible. Record actual commands, revisions, skips, environment exceptions and CI jobs in each acceptance report.

### 13.1. Mandatory decision regressions

- Apply 80, reject release of 30 at API and DB, undo 80 once, reapply 50 with fresh ID. Race two undos and cancellation against reapply. Assert each immutable inverse pair, original account snapshots, one gross cash inverse and no orphan event on failure between U and R. Test standalone advances and both directions.
- Race receipt versus supplier payment using identical stable identity with different signs, dates, methods and keys. Exactly one claim survives, including after retries and reversal. Prove separate accounts and tenants can reuse IDs, statement-first joins and weak twins need review. Exercise both switches independently with crossed roles, direct URL, replay and disabled worker.
- Assert every section 7.1 cutoff, both credit signs, same-day ordering and GL parity. Race note issue/void, invoice/bill void and period close against settlement using actual service paths and capture lock traces.
- Race finalization against generic draft posting, generic reversal, system posting and cancellation. Test direct SQL, mapping changes, before/on/after cutoff, multi-bank journals, two successive closes, reopen and refinalization. Verify original snapshot hashes and earlier protected periods after each step.

## 14. Migration, remaining decisions and stop gate

Keep a single functional currency and tenant isolation mandatory across all four slices. Qualified CA review and Delivery/COGS remain production adoption gates. No implementation is authorized by planning acceptance.

Start from 0020 after rechecking the single head. Use additive Alembic revisions per slice. Preflight existing nonzero paid fields, orphan links, historical credits, manual control balances and mapping collisions. Block affected activation for investigation. Install constraints, indexes, triggers, grants and policies before exposure. Add tenant permission catalog backfill, explicit grants and readiness probes. Verify fresh and existing organizations. Enable per tenant after signed opening ties and snapshot comparisons. No synthetic settlements, edits to old migrations or historical JE rewrites. Disable writes on rollback, retain readable history and forward-fix populated schemas. Allow downgrade only on empty new tables with proven compatibility. Prevent old writers bypassing settlement guards during rollout or rollback.

| Blocking decision before relevant slice | Recommended default and risk |
|---|---|
| Control and advance mappings, legacy manual balances | Approve dedicated leaves and opening bridge before first post. Mixed balances obscure party liabilities |
| Derived paid contract and dated corrections | Approve derived reads, separate settlement versions and dependent void guards. Stored current totals can corrupt prior reports |
| Credit handling and aging | Approve parent due date, separate credits, explicit unapply before reducing paid items. Avoid hiding negative balances |
| Movement evidence and staffing under approved identity rules | Require bank evidence or voucher and two users. Weak references require review. Small tenants may lack a second approver |
| Period policy and reversals | Default to open original period where supported. Require finance approval of later-period correction rules and backdating limits |
| Bank opening, CSV profile, retention and close | Approve first balance, secure file retention, exact matches and independent sign-off. Gaps invalidate subsequent closes |
| Accounting and adoption | Obtain qualified CA validation of advances, tax implications and corrections. Maintain Delivery/COGS gate and unsupported RCM blocks |

Defer FX, bank feeds, payment initiation, auto-clearing, cheque transit, cross-party netting, discounts, write-offs, tolerance adjustments, refunds, chargebacks, withholding, statutory filings, RCM, Delivery/COGS and unrelated AP draft line editing. No statutory assurance.

### `3D-3b` Deployment & Backfill Order

1. `alembic upgrade head` (applies `20261228_0022_supplier_payments` as `db_migrator`).
2. `python -m app.scripts.backfill_supplier_payments_3d3b --catalog-only` (upserts the 10 Admin-only `SUPPLIER_PAYMENTS_3D3B_PERMISSIONS`).
3. `python -m app.scripts.backfill_supplier_payments_3d3b --all-orgs` *(or `--tenant-id <uuid>`)* (syncs Admin grants and adds missing `1410 Supplier Advances` leaf for GL-initialized orgs, reporting COA collisions without overwriting).
4. Verify `/api/v1/health/ready` returns `supplier_payments_permissions: ok` and HTTP `200`. Activation remains opt-in (`supplier_payments_enabled=false` by default) and independent of `receipts_enabled`.

Stop before `3D-3b` frontend, live browser QA, local database backfills, `3D-3c`, `3D-3d`, and Delivery/COGS.

## 15. Phase 3D-3c Implementation Design (Historical AR & AP Aging — Backend Only)

**Baseline:** `main` at `e7e6ee6` ([CI 52582871507](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52582871507), 3/3 green), single Alembic head `20261228_0022`. **Schema decision:** read-only reporting over existing immutable tables — **zero new migrations** and **no stored aging balances**. If B9 `EXPLAIN ANALYZE` benchmarking demonstrates that an additional index is required, stop and propose it with evidence before changing migrations.

### 15.1. Superseding Route & Bucket Decisions

Compared to the earlier draft summary in Section 8, the approved Phase 3D-3c backend contract uses:

- **Routes (6 endpoints, matching `finance/router.py` `/reports/*` convention):**
  - `GET /api/v1/finance/reports/ar-aging` (summary + filtered totals + optional unfiltered control bridge)
  - `GET /api/v1/finance/reports/ar-aging/details` (document-level rows + filtered totals)
  - `GET /api/v1/finance/reports/ar-aging/export` (formula-safe CSV export, full filtered dataset, audit committed)
  - `GET /api/v1/finance/reports/ap-aging`
  - `GET /api/v1/finance/reports/ap-aging/details`
  - `GET /api/v1/finance/reports/ap-aging/export`
- **Mutually exclusive buckets (`days_overdue = max(0, as_of_date - due_date)`):**
  - `current`: `outstanding > 0` and `due_date >= as_of_date`
  - `1_30`: `outstanding > 0` and `1 <= days_overdue <= 30`
  - `31_60`: `outstanding > 0` and `31 <= days_overdue <= 60`
  - `61_90`: `outstanding > 0` and `61 <= days_overdue <= 90`
  - `91_plus`: `outstanding > 0` and `days_overdue >= 91`
  - `unclassified`: `outstanding > 0` and `due_date IS NULL` (explicit count & amount; never mapped to `current` or silently dropped)
  - `negative_balance`: `outstanding < 0` (explicit signed amount & count; never silently discarded or netted into positive aging buckets)
- **Universal sum identity:** `current + 1_30 + 31_60 + 61_90 + 91_plus + unclassified + negative_balance = total_outstanding` for every party row and for `totals`.
- **Schema notes verified at `e7e6ee6`:** Both `ar_invoices.due_date` and `ap_bills.due_date` are `NOT NULL` in existing schema (`CHECK due_date >= invoice_date` / `due_date >= supplier_invoice_date`); SQL still classifies `due_date IS NULL` into `unclassified` as defense-in-depth. `crm_accounts` has no `code` column, so `party_code` is nullable (`None` for AR; `proc_suppliers.code` for AP). Both `ar_credit_debit_notes.original_invoice_id` and `ap_credit_debit_notes.original_bill_id` are `NOT NULL`, so linked notes always age with their parent document.

### 15.2. Authoritative Sources & Effective-Date Rules

| Domain | Base documents | Linked adjustments (parent-aggregated) | Allocations (parent-aggregated) | Separate advances | GL control |
|---|---|---|---|---|---|
| **AR** | `ar_invoices`: `deleted_at IS NULL`, `invoice_date <= D`, `(status='issued' OR (status='void' AND void_date > D))` | `ar_credit_debit_notes`: `deleted_at IS NULL`, `note_date <= D`, `(status='issued' OR (status='void' AND void_date > D))`; `+debit_note - credit_note` | `fin_payment_allocations` JOIN `fin_payment_events`: `invoice_id IS NOT NULL`, `effective_date <= D`; `apply = +amount`, `unapply = -amount` | `fin_payment_events` JOIN `fin_payments`: `direction='receipt'`, `status IN ('posted','reversed')`, `effective_date <= D`; `SUM(advance_delta)` (`2410`, never subtracted from aging) | `1200` (`debit - credit`), `2410` (`credit - debit`), `posting_date <= D`, `status IN ('posted','reversed')` |
| **AP** | `ap_bills`: `deleted_at IS NULL`, `posting_date <= D`, `(status='posted' OR (status='void' AND void_date > D))` | `ap_credit_debit_notes`: `deleted_at IS NULL`, `posting_date <= D`, `(status='posted' OR (status='void' AND void_date > D))`; buyer signs `+credit_note - debit_note` | `fin_payment_allocations` JOIN `fin_payment_events`: `bill_id IS NOT NULL`, `effective_date <= D`; `apply = +amount`, `unapply = -amount` | `fin_payment_events` JOIN `fin_payments`: `direction='supplier_payment'`, `status IN ('posted','reversed')`, `effective_date <= D`; `SUM(advance_delta)` (`1410`, never subtracted from aging) | `2100` (`credit - debit`), `1410` (`debit - credit`), `posting_date <= D`, `status IN ('posted','reversed')`; `2150 GRNI` excluded |

- **Organization timezone & currency:** Default `as_of_date` (when omitted) uses existing `org_today(settings_row)` (`inventory_gl/posting.py`, IANA `organization_settings.timezone`, UTC fallback). Functional currency comes from `organization_settings.gl_functional_currency`; uninitialized GL returns `409 Conflict`.
- **Disabled features:** `receipts_enabled=false` and `supplier_payments_enabled=false` do **not** block aging reports; zero-transaction organizations return empty lists, `0.00` totals, and `is_reconciled=true`.
- **Historical immutability:** Reports never mutate invoices, bills, notes, allocations, journals, or payment events, and never rely on current `amount_paid` or current `reversed` status flags.

### 15.3. Reconciliation Bridge & Leakage Guard

- Unfiltered summary requests (`customer_id`/`supplier_id`, `bucket`, `q`, and `overdue_only` all unset) return a `reconciliation` bridge comparing:
  - `aging_total` vs full subledger balance (catching any hypothetical orphan notes) vs GL control balance (`1200` / `2100`), split into `gl_module_posted`, `gl_payments_module_posted`, and `gl_manual_or_other`.
  - `advance_subledger_total` vs advance GL balance (`2410` / `1410`), split into `advance_gl_payments_module_posted` and `advance_gl_manual_or_other`.
  - `variance = subledger - gl_control`; `is_reconciled` is true strictly when `variance == 0.00` (and manual/other balances remain visible even if offsetting).
- Filtered requests return `totals` strictly for the **entire filtered dataset** (independent of `limit`/`offset`), and `reconciliation: null` so narrowed subtotals are never conflated with full control balances.
- Parties with `total_outstanding == 0.00` **and** `unapplied_advance != 0.00` remain visible on unfiltered summaries so party advances sum exactly to `totals.unapplied_advance`.
- `has_anomalies` flags `negative_balance_count > 0 OR unclassified_count > 0`.

### 15.4. Permissions, Backfill, Readiness & Exports

- **4 Admin-only permissions (`AGING_3D3C_PERMISSIONS`):**
  - `finance:ar_aging:read`
  - `finance:ar_aging:export`
  - `finance:ap_aging:read`
  - `finance:ap_aging:export`
  - Zero default grants for `sales_manager`, `sales_rep`, `read_only`, or `member`.
- **Backfill:** `backend/app/scripts/backfill_aging_3d3c.py` (`--catalog-only`, `--tenant-id`, `--all-orgs`), fail-closed `db_target_guard` validation before connecting.
- **Readiness:** `/api/v1/health/ready` reports `aging_permissions` (`ok` / `unavailable`, returning HTTP `503` when missing).
- **CSV exports:** Reuse `render_csv_rows` (formula escaping for `= + - @ \t \r`), `EXPORT_MAX_ROWS = 5000` (raising `BadRequestError` HTTP `400` **before** `record_audit_event` on `> 5,000` rows — fixed in `8e2db8c`), Redis rate limiting (`ratelimit:{ar,ap}_aging_export:{tenant_id}:{user_id}`), exact same filter predicates and ordering as `/details`, `record_audit_event(...)`, and explicit `await session.commit()` verified from a new DB session.

### 15.5. SQL Aggregation & Single-Snapshot Concurrency Model

- **No N+1, no Python aggregation, no join multiplication:** Pre-aggregate notes (`GROUP BY original_doc_id`) and net allocations (`GROUP BY doc_id`) in separate CTEs before `LEFT JOIN`ing onto base documents. Pre-aggregate advances (`GROUP BY party_id`) in a separate CTE before `FULL OUTER`/key-union join onto party summaries (portable SQLite/PostgreSQL syntax via `UNION` of party IDs + `LEFT JOIN`).
- **Single-statement MVCC snapshot:** Summary (`rows` + `totals` + `reconciliation`) and details (`rows` + `totals`) each execute as a **single SQL query** anchored on a 1-row totals CTE `LEFT JOIN`ed to the bounded `LIMIT/OFFSET` page slice. Under PostgreSQL MVCC, concurrent payment posting or reversal cannot split totals from rows or GL balances, without needing `SET TRANSACTION` after auth queries or timing sleeps.
- **Filters & deterministic ordering:**
  - Summary: `as_of_date`, `customer_id`/`supplier_id`, `bucket`, `q`, `overdue_only`, `limit` (`1..200`, default `50`), `offset` (`>=0`). Ordered by `party_name ASC, party_id ASC`.
  - Details: same filters (`limit` `1..200`, default `50`). Ordered by `due_date ASC NULLS LAST, doc_date ASC, doc_id ASC`.
  - Export: same filters (all filtered rows up to `EXPORT_MAX_ROWS = 5000`).

### 15.6. Test Matrix (B1–B10)

- **B1/B2:** Exact `Decimal` arithmetic (no float), all bucket boundaries (`future`, `0`, `1`, `30`, `31`, `60`, `61`, `90`, `91`), leap year, month-end, FY boundary, `unclassified` missing-due-date defense-in-depth, explicit `negative_balance` handling, `1`-cent & awkward decimals, org timezone default `as_of_date`.
- **B3/B4/B5:** Scenario A (AR full timeline `10000 -> 3000 -> 10000 -> 3000 -> 10000` re-queried after reversal), Scenario B (AP `9440 -> 4440 -> 4000`, reversal, exact `2100` tie-out), Scenario C (demo-equivalent fixture: AR `3275.00`, Adv `2100.00`, AP `4440.00`, Sup Adv `2000.00`, Inv `48000.00`, GRNI `0.00`), multiple notes/receipts/payments, same-day events, historical voids, manual GL variance exposed (never plugged), disabled-feature & zero-tx orgs, regression of existing AR/AP reconciliation.
- **B6/B7/B8:** API filtering/pagination/totals independence, RBAC (Admin, aging read-only, export-only, denied), cross-tenant isolation & missing tenant context under live PG `app_runtime` FORCE RLS, CSV formula escaping, export audit persistence read from a NEW session, backfill run twice, readiness check, generic route-commit check, OpenAPI/TS contract sync.
- **B9/B10:** Disposable PG benchmark (`>=100` customers, `>=100` suppliers, `>=1000` AR invoices, `>=1000` AP bills, notes/payments/allocations) with query counts, wall timings, and `EXPLAIN ANALYZE`; barrier-synchronized live concurrency tests during payment posting and reversal (no timing sleeps).

### 15.7. Deployment & Backfill Order (`3D-3c`)

1. Ensure Alembic is at `20261228_0022` (Phase `3D-3c` adds **zero** migrations and **zero** COA accounts).
2. `python -m app.scripts.backfill_aging_3d3c --catalog-only` (upserts the 4 Admin-only `AGING_3D3C_PERMISSIONS`).
3. `python -m app.scripts.backfill_aging_3d3c --all-orgs` *(or `--tenant-id <uuid>`)* (syncs Admin-only grants per active organization; zero grants added to non-Admin roles).
4. Verify `/api/v1/health/ready` returns `aging_permissions: ok` and HTTP `200`.

### 15.8. Frontend Status & Route (`/finance/aging`)

- **Status:** `BACKEND COMPLETE` (`37bee52`, Step 0 CSV fix `8e2db8c`) · `FRONTEND COMPLETE` (`ed593ea`–`2c5b755`, [CI 52601269622](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52601269622)) · `LIVE BROWSER QA PENDING`.
- **Route & RBAC:** `/finance/aging` gated on `finance:ar_aging:read` or `finance:ap_aging:read`; CSV exports gated separately on `finance:{ar,ap}_aging:export`; drilldown links gated on `finance:invoices:read` / `finance:ap_bills:read`; optional party filter dropdowns gated on `crm:accounts:read` / `procurement:suppliers:read`.
- **UI guarantees:** Server-driven `org_today` default `as_of_date`, shareable URL query params, dynamic ISO currency (never hardcoded `INR`/`₹`), exact signed `BigInt` minor-unit math, separate unapplied advances (`2410`/`1410`), independent reconciliation & anomaly panel (exact `"Clear filters to view full reconciliation."` when filtered; zero control variance never hides advance/manual/anomaly mismatches), and double-click-safe CSV exports surfacing HTTP `400` (`> 5,000` rows) & `429`.

*Local database backfills, Docker demo rebuild, `3D-3c` live browser QA, `3D-3d` bank reconciliation, Delivery/COGS, and qualified CA review remain pending.*
