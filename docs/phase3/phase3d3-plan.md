# Phase 3D-3 | Receipts, supplier payments, aging and bank reconciliation

**Status: Phase 3D-3a DONE; Phase 3D-3b DONE (live Chromium QA PASS); Phase 3D-3c `DONE` (live Chromium QA PASS, Step 1 closure `5d3f8c1`–`3ad43b2`, Step 0.2 live same-tab org-switch + AP `9440→4440→4000→9000` QA underway); Phase 3D-3d Bank Reconciliation `APPROVED — BACKEND IMPLEMENTATION IN PROGRESS` (D1–D6, A1–A10 & 3 audit amendments in Section 16; backend only, no frontend).** (3D-3a live QA [CI 52345712707](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52345712707), [Phase 3D-3a Live QA Report](../qa/phase3d3a-live-qa-report.md); 3D-3b backend `0e76366`–`69437d5` [CI 52363069505](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52363069505), frontend `5ac9c22`–`daa7a27` [CI 52550433146](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52550433146), live QA [CI 52562022163](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52562022163), [Phase 3D-3b Live QA Report](../qa/phase3d3b-live-qa-report.md), banner closure `f6db87a` [CI 52565429487](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52565429487), migration `20261228_0022_supplier_payments`; 3D-3c backend `8cfca18`–`37bee52` [CI 52593589692](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52593589692), frontend `ed593ea`–`2c5b755` [CI 52601269622](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52601269622), live QA `000285c` / `0e64328` [CI 52780687283](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52780687283), [Phase 3D-3c Live QA Report](../qa/phase3d3c-live-qa-report.md)). **Qualified CA review** and **Delivery/COGS** adoption gates remain mandatory before real business adoption; no production accounting compliance claim is made.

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

*Local database backfills, Docker demo rebuild, `3D-3d` bank reconciliation implementation (Section 16 awaiting approval), Delivery/COGS, and qualified CA review remain pending.*

## 16. Phase 3D-3d Detailed Implementation Plan — Bank Reconciliation

**Status:** `PLANNING COMPLETE — APPROVAL PENDING` (no application code, migration `0023`, or frontend changes authorized yet).
**Baseline:** `main` at `0e64328` (CI [52780687283](https://github.com/Tamilcreation/CRM-ERP-Business-suite/actions/runs/52780687283), 3/3 green), single Alembic head `20261228_0022`.

### 16.1. Architecture Audit — Reusable Foundations vs. New Components

Verified directly against `backend/app/modules/` at `0e64328`:

| Existing Asset | Verified Detail | Reuse / Gap for `3D-3d` |
|---|---|---|
| `fin_payment_accounts` (`payments/models.py`) | Distinguishes `account_kind IN ('cash','bank')`, `UNIQUE(tenant_id, id)`, `UNIQUE(tenant_id, gl_account_id)`, single functional `currency`, `masked_label`, `method_allowlist`, `effective_from`/`effective_to`, `is_active`, `version`. | **Reuse directly** as the bank-account root (`WHERE account_kind = 'bank'`). Reject `'cash'` accounts in all reconciliation APIs. Note: `accounts_service.py` does not yet block remapping/deactivating an account with finalized statements — add guard check. |
| `fin_bank_movements` (`payments/models.py`) | Permanent cross-direction `UNIQUE(tenant_id, physical_bank_account_id, canonical_transaction_id)` across receipts, supplier payments, and reversals. | **Reuse directly** as the optional hard identity link (`bank_movement_id`) on statement lines (`statement-first` or `payment-first` arrival). |
| `fin_payments` & `fin_payment_events` | Immutable payment facts with `bank_movement_id` FK (`uq_fin_payments_tenant_bank_mvt`), `effective_date`, `method`, `raw_reference`, `normalized_reference`, `canonical_transaction_id`, `status`. | **Reuse read-only** for ERP candidate provenance & payment drilldown links (gated by `finance:{receipts,supplier_payments}:read`). |
| `fin_journal_entries` & `fin_journal_lines` (`finance/models.py`) | `UNIQUE(tenant_id, id)` (`uq_fin_journal_lines_tenant_id_id`), `posting_date`, `source_module` (`manual`, `opening_balance`, `sales`, `inventory`, `procurement`, `ar`, `ap`, `payments`), `debit_amount`/`credit_amount` `NUMERIC(18,2)`, `status IN ('posted','reversed')`. | **Reuse directly** as the sole authoritative ERP transaction source for bank GL lines (composite FK `(tenant_id, journal_line_id)`). Includes manual bank JEs, opening balances, and payment reversals at original dates. |
| `finance/posting_service.py` | `post_journal_entry`, `reverse_journal_entry`, and `post_system_journal_entry` all lock `organization_settings` `FOR SHARE` → `FY` → `period` → `accounts` `FOR SHARE` → entry. | **Minimal hook required:** acquire shared tenant bank-write fence after command claim (and validate prospective bank GL line `posting_date > finalized_through_date`). Same check on `journals_service.py` draft edits affecting posted lines is unnecessary because only posted/reversed JEs are frozen; backstop via PostgreSQL trigger. |
| `fin_fiscal_years` / `fin_fiscal_periods` | `open` / `soft_closed` / `hard_closed`, `FY` locked before `period`. | **Keep independent** — bank finalization never replaces fiscal period close and fiscal open periods never override finalized bank cutoffs. |
| CSV/Audit/Idempotency/Rate-Limit | `render_csv_rows`, `EXPORT_MAX_ROWS = 5000`, `record_audit_event`, `begin_idempotency`/`complete_idempotency`, `_enforce_redis_window_limit`. | **Reuse across all `3D-3d` routes** (note: `ap/bills_service.py` and `ap/notes_service.py` aligned to 10/300s Redis limiting in `5d3f8c1`, bringing existing exports to 20/20). |
| `organizations` / `rbac/catalog.py` | Permission naming `<module>:<resource>:<action>`, Admin-only default grants for finance slices. | Add `BANK_RECON_3D3D_PERMISSIONS` + `backfill_bank_recon_3d3d.py` + `/health/ready` check. |

**Conflict check:** Zero conflicts with `3D-1`–`3D-3c`. Existing `fin_payment_accounts` enforces `UNIQUE(tenant_id, gl_account_id)` — bank reconciliation therefore maps cleanly 1:1 to each bank GL leaf. Multiple historical bank statements link sequentially via `physical_bank_account_id` + `opening_balance` continuity.

### 16.2. Scope (B1–B10)

#### B1 — Bank Accounts & Currency
- Reconcile **only** `fin_payment_accounts` with `account_kind = 'bank'`, `is_active = true`, `currency = organization_settings.gl_functional_currency` (single functional currency for initial release).
- Cash accounts (`account_kind = 'cash'`) are explicitly rejected (`422 cash_account_not_reconcilable`).
- Inactive bank accounts remain readable for historical finalized statements; new statement imports require an active bank account mapping.
- First statement for a bank account requires explicit **opening reconciliation baseline** (opening statement balance, book balance as of `period_start - 1`, and enumerated prior uncleared ERP items if `statement_opening != book_opening`). Unexplained opening gaps block activation/finalization.

#### B2 — Bank Statement CSV Import & Preview
- **Synchronous bounded import** (no background worker required for initial release):
  - Max file size: **2 MB** UTF-8 (reject invalid encoding, binary files, NUL bytes).
  - Max rows per statement: **5,000** data rows (`EXPORT_MAX_ROWS`-consistent bound).
  - Supported explicit column mapping: `booking_date`, optional `value_date`, `description`, optional `reference`, optional `bank_tx_id`, plus **either** single signed `amount` **or** separate `debit`/`credit` columns (never both populated on one row; reject ambiguous signs or both empty/zero).
  - Explicit `date_format` parameter (`YYYY-MM-DD`, `DD/MM/YYYY`, `MM/DD/YYYY`); no ambiguous auto-guessing.
  - Strict `Decimal` parsing to exact 2 decimal places (`NUMERIC(18,2)`); reject floats, scientific notation, >2 decimals, non-finite values, or `abs(amount) > 999999999999999.99`.
  - Normalize perspective: **inflow (deposit) = `+`**, **outflow (withdrawal/charge) = `-`**.
- **Preview endpoint** validates every row, returns row-level errors, computed signed movement sum, continuity check, duplicate warnings, and a preview digest without writing financial rows.
- **Exact duplicate vs. legitimate duplicate-looking twins:**
  - **Hard block (`409 duplicate_statement_file`):** identical raw file `SHA-256` digest for the same `(tenant_id, bank_account_id)` (ignoring cancelled/superseded drafts only if explicitly replaced via supersede link).
  - **Hard block (`409 duplicate_bank_transaction_id`):** repeated non-null `canonical_transaction_id` on the same `(tenant_id, bank_account_id)` across **any** active (non-superseded) statement, even in reordered files.
  - **Soft warning (`duplicate_warning = true`, review required):** identical `(booking_date, signed_amount, normalized_reference)` with null or distinct `bank_tx_id` (same-day twin payments/deposits). Stored with deterministic `occurrence_index` (`1, 2, ...`). Cannot finalize until an independent reviewer records `duplicate_review_status = 'accepted'` with reason/evidence (or removes/supersedes the draft import).
- **Security:** Never store raw CSV bytes or bank account numbers in logs/audit payloads; mask account labels (`masked_label`). Retain file `SHA-256`, row count, and sanitized line fields only.

#### B3 — Statement Balance Validation & Period Continuity
- Require `period_start <= period_end <= org_today(settings_row)`.
- Every line `booking_date` must satisfy `period_start <= booking_date <= period_end` (otherwise `422 line_date_out_of_period`).
- **Exact balance identity (fail closed):** `opening_balance + SUM(signed_amount) == closing_balance`. Any mismatch (even `0.01`) rejects publication with `422 statement_balance_mismatch` showing expected vs. provided closing balance.
- **No overlapping periods:** for the same `(tenant_id, bank_account_id)`, active non-superseded statements must have disjoint `[period_start, period_end]` ranges (`409 overlapping_statement_period`).
- **Consecutive continuity:** if a prior finalized statement exists, require `new.period_start == prior.period_end + 1 day` (or warn/block gaps per approved decision — **default: hard-block gaps and opening mismatch**, `409 opening_balance_continuity_error`, unless explicitly approved via a documented opening baseline reset).
- First statement baseline: `opening_balance == prior_book_balance + prior_uncleared_erp_credits - prior_uncleared_erp_debits` (if prior uncleared items exist, enumerate them; otherwise `opening_balance == book_balance(period_start - 1)`).

#### B4 — ERP Transaction Discovery
- Authoritative query reads `fin_journal_lines` JOIN `fin_journal_entries` WHERE:
  - `tenant_id = :tenant_id`
  - `account_id = :bank_gl_account_id`
  - `currency = :functional_currency`
  - `entry.deleted_at IS NULL`
  - `entry.status IN ('posted', 'reversed')` *(reversed originals MUST stay visible at their original `posting_date`; their inverse entries appear independently at the inverse's `posting_date`)*
  - `entry.posting_date <= statement.period_end`
  - Not currently owned by an active `fin_bank_match_links` row (except links belonging to the statement currently being inspected).
- Signed ERP amount: `debit_amount - credit_amount` (positive = book inflow, negative = book outflow).
- Provenance badges: `payments` (with payment number + direction + counterparty — detail link gated on `finance:receipts:read` / `finance:supplier_payments:read`), `manual` / `opening_balance` (explicit `"Manual GL"` tag — never hidden!), or other `source_module`.
- Includes prior-period unmatched ERP lines automatically (supports consecutive-month clearing).

#### B5 — Matching Engine (Manual + Read-Only Suggestions)
- **Never silently auto-confirm.** Suggestions are read-only ranked candidates returned by `GET .../candidates`:
  1. **Tier 1 (Exact Bank ID):** `statement_line.bank_movement_id == payment.bank_movement_id` AND exact `signed_amount` AND same account (`score = 100`).
  2. **Tier 2 (Exact Reference & Amount):** exact `normalized_reference` AND exact `signed_amount` AND `abs(booking_date - posting_date) <= 3 days` (`score = 80`).
  3. **Tier 3 (Exact Amount & Window):** exact `signed_amount` AND `abs(booking_date - posting_date) <= 3 days` (`score = 50`, requires explicit reference/evidence note).
- **Initial release matching modes (minimal, exact, zero tolerance):**
  - `1:1` (one statement line ↔ one bank GL line).
  - `1:N` (one bank deposit/payout ↔ multiple bank GL lines summing exactly to `signed_amount`).
  - `N:1` (multiple bank lines ↔ one bank GL line summing exactly to `signed_amount`).
  - *(Optional, pending approval — see §16.7 D4)* `erp_offset_pair`: strictly pairs an original `payments` `P` bank GL line with its exact reciprocal `R` bank GL line (`sum = 0.00`, zero statement lines) when a bounced/cancelled payment never appeared on the bank statement.
- **Explicitly rejected in initial release:** tolerance/rounding plugs, partial line consumption, `M:N` arbitrary clusters, cross-account matching, cross-currency matching, cross-tenant matching.
- **Exact sum invariant:** `SUM(statement_lines.signed_amount) == SUM(journal_lines.signed_amount)` (`422 match_sum_mismatch`).
- **Double-match prevention:** partial unique indexes `uq_fin_bank_match_links_active_stmt_line` on `(tenant_id, statement_line_id) WHERE released_at IS NULL` and `uq_fin_bank_match_links_active_je_line` on `(tenant_id, journal_line_id) WHERE released_at IS NULL`.
- **Match creates ZERO GL journal entries** and modifies zero bank, AR, AP, GRNI, inventory, or tax balances.

#### B6 — Unmatched & Exception Classification
- Every unmatched item falls into an explicit bucket on the reconciliation summary:
  - **Unmatched ERP inflows (`deposits_in_transit`):** `je_signed > 0`, carried forward automatically to the next statement.
  - **Unmatched ERP outflows (`outstanding_payments`):** `je_signed < 0`, carried forward automatically.
  - **Unmatched bank inflows (`bank_credits_unrecorded`):** `stmt_signed > 0` (e.g., bank interest, unknown deposit) — **blocks finalize** until recorded in GL through an approved workflow and matched!
  - **Unmatched bank outflows (`bank_debits_unrecorded`):** `stmt_signed < 0` (e.g., bank fee, NSF debit) — **blocks finalize** until recorded in GL through an approved workflow and matched!
- Bank reconciliation **never auto-posts** bank charges, interest, or adjustment JEs.

#### B7 — Signed Reconciliation Equation
For cutoff `D = statement.period_end`:
- `unmatched_erp_debit_total = SUM(je_signed) WHERE je_signed > 0 AND unmatched as of D` (`>= 0.00`)
- `unmatched_erp_credit_total = SUM(-je_signed) WHERE je_signed < 0 AND unmatched as of D` (`>= 0.00`)
- `unmatched_bank_inflow_total = SUM(stmt_signed) WHERE stmt_signed > 0 AND unmatched on active statements <= D` (`>= 0.00`)
- `unmatched_bank_outflow_total = SUM(-stmt_signed) WHERE stmt_signed < 0 AND unmatched on active statements <= D` (`>= 0.00`)
- `adjusted_statement_balance = statement.closing_balance + unmatched_erp_debit_total - unmatched_erp_credit_total`
- `adjusted_book_balance = book_closing_balance(D) + unmatched_bank_inflow_total - unmatched_bank_outflow_total`
- `unexplained_difference = adjusted_statement_balance - adjusted_book_balance`

**Finalization gate:** Requires ALL of:
1. `unexplained_difference == 0.00`
2. `unmatched_bank_inflow_count == 0` AND `unmatched_bank_outflow_count == 0` (every bank line explained and matched)
3. Zero unresolved `duplicate_warning` lines (`pending_duplicate_review_count == 0`)
4. Opening continuity satisfied against prior finalized statement (or approved opening baseline)
5. Independent approver (`importer/matcher != finalizer`, unless explicitly overridden by a separate org policy — **default: SoD strictly enforced with no Admin bypass!**).

#### B8 — Lifecycle, SoD, Reopen & Finalized Cutoff GL Invariant
- **States:** `staged` → `validated` → `in_review` → `finalized` (plus `cancelled` / `superseded` for unfinalized drafts after releasing any matches).
- **Finalized snapshots:** append-only `fin_bank_statement_revisions` stores `revision_number`, `statement_opening`, `statement_closing`, `book_closing`, `adjusted_statement`, `adjusted_book`, `unexplained_difference`, full ordered line/match/outstanding JSONB snapshot, `snapshot_sha256`, `finalized_by_membership_id`, `finalized_at`, `supersedes_revision_id`. Original snapshots remain queryable byte-for-byte after reopen.
- **Reopen rules:**
  - **Latest-first only** (`409 reopen_not_latest` if a newer finalized statement exists for the same bank account).
  - Requires `finance:bank_recon:reopen`, mandatory `reason` (min 10 chars), `expected_version`, `Idempotency-Key`, and **independent approver** (`reopener != original_finalizer`).
  - Atomically records a reopen event, clears active finalized cutoff back to `prior.period_end` (or `NULL` if first statement), transitions statement back to `in_review` (retaining matches until explicitly released), and preserves the superseded revision row forever.
- **Finalized cutoff GL invariant (§11.1 enforcement):**
  - `fin_bank_account_guards` stores `(tenant_id, physical_bank_account_id, gl_account_id, finalized_through_date, version)`.
  - Every potential GL writer (`finance/posting_service.py`: manual post, opening balance, generic reverse, `post_system_journal_entry` covering AR/AP/Inventory/Payments) acquires a **shared** tenant bank-write fence (`pg_advisory_xact_lock_shared(hashtext('bank_fence:' || tenant_id))`) immediately after command claim and before service locks, then rejects any new bank GL line where `posting_date <= guard.finalized_through_date` (`409 bank_period_finalized`).
  - Finalize, reopen, and bank-account deactivation/remapping acquire the **exclusive** fence (`pg_advisory_xact_lock(...)`) first, lock `fin_bank_account_guards FOR UPDATE`, re-read committed lines & matches, and commit atomically.
  - Non-bank `A`/`U` payment events do not touch `1120` and are unaffected. Later open-date reversals (`posting_date > finalized_through_date`) append a new line cleanly without mutating the finalized period!
  - **PostgreSQL trigger backstop:** `BEFORE INSERT OR UPDATE OR DELETE` trigger on `fin_journal_lines` (scoped via `fin_bank_account_guards` for `posted`/`reversed` entries) rejects direct SQL tampering into finalized bank dates even outside the API!

#### B9 — Permissions, Backfill, Readiness & Tenant Isolation
7 new Admin-only permissions (`BANK_RECON_3D3D_PERMISSIONS`, zero default grants for `sales_manager`, `sales_rep`, `read_only`, `member`):
- `finance:bank_recon:read` — view bank accounts (recon view), statements, lines, candidates, summary, immutable revisions
- `finance:bank_recon:import` — preview, confirm CSV import, cancel/supersede draft statement, record opening baseline
- `finance:bank_recon:match` — create match groups (`1:1`, `1:N`, `N:1`) and accept duplicate-warning reviews
- `finance:bank_recon:unmatch` — release active match groups on unfinalized statements with reason
- `finance:bank_recon:finalize` — submit to review & finalize statement (independent of importer/matcher)
- `finance:bank_recon:reopen` — reopen latest finalized statement with reason (independent of finalizer)
- `finance:bank_recon:export` — formula-safe CSV export of statement lines, matches & reconciliation summary (`5,000`-row cap, Redis 10/300s rate limit, durable audit commit)

Every new table uses `tenant_id`, `UNIQUE(tenant_id, id)`, composite tenant-safe FKs, `ENABLE ROW LEVEL SECURITY` + `FORCE ROW LEVEL SECURITY` (`USING` & `WITH CHECK tenant_id = current_app_tenant_id()`), and least-privilege `app_runtime` grants (`NO TRUNCATE`, `NO DELETE` on immutable revision/match history). Backfill: `backend/app/scripts/backfill_bank_recon_3d3d.py` (`--catalog-only`, `--tenant-id`, `--all-orgs`), fail-closed `db_target_guard`, readiness probe `bank_recon_permissions` on `/api/v1/health/ready`.

#### B10 — Global Lock Order, Concurrency & Idempotency
Global lock order extension (preserving §9.2):
1. Claim idempotency (`begin_idempotency` / `fin_bank_recon_commands`).
2. **Bank-write fence:** `SHARED` for GL writers; `EXCLUSIVE` for finalize, reopen, and bank account mapping updates.
3. `organization_settings` `FOR SHARE`.
4. `fin_bank_account_guards` `FOR UPDATE` (finalize/reopen/match) or `FOR SHARE` (GL writers), ordered by `physical_bank_account_id ASC`.
5. `fin_bank_statements` `FOR UPDATE` (ordered by `id ASC`).
6. `fin_bank_statement_lines` `FOR UPDATE` (ordered by `id ASC`).
7. `fin_journal_lines` `FOR SHARE` (ordered by `id ASC`, checking active ownership & `posting_date`).
8. `fin_bank_matches` / `fin_bank_match_links` `FOR UPDATE` (ordered by `id ASC`).

Every mutating endpoint requires `Idempotency-Key` (and `expected_version` on updates/transitions). All 7 target concurrency races must be tested deterministically with barriers (no timing sleeps) × 2 orderings × 20 iterations:
1. Duplicate statement file upload (same SHA-256) vs. concurrent upload.
2. Two reviewers matching the same statement line simultaneously.
3. Two reviewers matching the same ERP bank GL line simultaneously.
4. Match vs. unmatch on the same statement line.
5. Finalize vs. manual bank JE post dated `<= period_end`.
6. Finalize vs. customer receipt / supplier payment post dated `<= period_end`.
7. Reopen latest vs. concurrent finalize of next statement / reversal post.

### 16.3. Accounting Acceptance Scenarios (14 Independent Proofs)

Every scenario assumes single currency `INR`, bank GL `1120`, and **zero GL entries created by matching, finalizing, or reopening**:

| # | Scenario | Opening (Stmt / Book) | Activity | Closing (Stmt / Book) | Bridge (`Adj Stmt` vs `Adj Book`) | Diff / Gate |
|---|---|---|---|---|---|---|
| 1 | Clean 1:1 receipt | `5000.00 / 5000.00` | Stmt `+1000.00`; ERP `Dr 1120 / Cr 2410 1000.00` | `6000.00 / 6000.00` | `6000.00 = 6000.00` | `0.00` · Finalize OK |
| 2 | Clean 1:1 supplier payment | `6000.00 / 6000.00` | Stmt `-400.00`; ERP `Dr 1410 / Cr 1120 400.00` | `5600.00 / 5600.00` | `5600.00 = 5600.00` | `0.00` · Finalize OK |
| 3 | `1:N` batch deposit | `0.00 / 0.00` | 1 stmt `+1500.00` ↔ 3 ERP `+500, +600, +400` | `1500.00 / 1500.00` | `1500.00 = 1500.00` | `0.00` (`+1499.99` rejected `422`) |
| 4 | `N:1` split payout | `2000.00 / 2000.00` | 2 stmt `-700, -300` ↔ 1 ERP `-1000.00` | `1000.00 / 1000.00` | `1000.00 = 1000.00` | `0.00` · Finalize OK |
| 5 | Deposit in transit | `1000.00 / 1000.00` | ERP `+250.00` only | `1000.00 / 1250.00` | `1000+250 = 1250` | `0.00` · Finalize OK (carries `+250`) |
| 6 | Outstanding payment | `1000.00 / 1000.00` | ERP `-180.00` only | `1000.00 / 820.00` | `1000-180 = 820` | `0.00` · Finalize OK (carries `-180`) |
| 7 | Unrecorded bank fee | `1000.00 / 1000.00` | Stmt `-25.00`; after JE `Dr 5xxx / Cr 1120 25.00` | `975.00 / 1000→975` | Before: `975 = 1000-25` | `0.00` · Blocked before JE; OK after match |
| 8 | Unrecorded bank interest | `1000.00 / 1000.00` | Stmt `+40.00`; after JE `Dr 1120 / Cr 4xxx 40.00` | `1040.00 / 1000→1040` | Before: `1040 = 1000+40` | `0.00` · Blocked before JE; OK after match |
| 9 | Same-day identical twins | `2000.00 / 2000.00` | 2 stmt `-500.00` (distinct IDs/occ `1,2`) ↔ 2 ERP `-500.00` | `1000.00 / 1000.00` | `1000.00 = 1000.00` | `0.00` · Requires duplicate review |
| 10 | Duplicate file & ID block | Any | Re-upload same bytes or reused `bank_tx_id` | Unchanged | Unchanged | `409` · Zero rows inserted |
| 11 | Payment reversal pair | `1000.00 / 1000.00` | ERP `P +900.00` & `R -900.00` (both visible) | `1000.00 / 1000.00` | `1000+900-900 = 1000` | `0.00` · Both retained in history |
| 12 | Consecutive months | M1 end `1000 / 1250` | M2 stmt opens `1000`, line `+250` clears M1 ERP `+250` | `1250.00 / 1250.00` | `1250.00 = 1250.00` | `0.00` · M1 snapshot unchanged |
| 13 | Finalized cutoff & late rev | M1 finalized `2026-12-31` | Post dated `2026-12-20` blocked; rev dated `2027-01-05` OK | M1 unchanged | M1 snapshot byte-exact | `409 bank_period_finalized` |
| 14 | Reopen latest-first & gap | M1 & M2 finalized | Reopen M1 rejected; reopen M2 restores cutoff `2026-12-31`; gap rejected | M2 `in_review`, rev preserved | Continuity enforced | `409 reopen_not_latest` / `opening_balance_continuity_error` |

**Subledger invariance proof:** Across all 14 scenarios, `1200 AR`, `2100 AP`, `2150 GRNI`, `1300/1310 Inventory`, `2410 Customer Advances`, `1410 Supplier Advances`, `ar_invoices`, `ap_bills`, and `fin_journal_entries` change by **exactly `0.00`** from any reconciliation endpoint.

### 16.4. Proposed Migration `20270101_0023_bank_reconciliation` (NOT CREATED YET)

Single additive revision descending from `20261228_0022`. Zero edits to migrations `0001`–`0022` or existing RLS policies.

| Table | Key Columns & Constraints (`NUMERIC(18,2)` exact decimals, composite `(tenant_id, ...)` FKs) |
|---|---|
| `fin_bank_account_guards` | `id`, `tenant_id`, `physical_bank_account_id` (`FK fin_payment_accounts`), `gl_account_id` (`FK fin_accounts`), `opening_baseline_date`, `opening_statement_balance`, `opening_book_balance`, `finalized_through_date` (nullable), `version >= 1`. `UNIQUE(tenant_id, physical_bank_account_id)`, `UNIQUE(tenant_id, gl_account_id)`. |
| `fin_bank_statements` | `id`, `tenant_id`, `physical_bank_account_id` (`FK fin_payment_accounts`), `period_start`, `period_end`, `currency`, `opening_balance`, `closing_balance`, `line_count`, `net_movement_amount`, `file_sha256` (`CHAR(64)`), `status IN ('staged','validated','in_review','finalized','cancelled','superseded')`, `supersedes_statement_id` (self-FK), `current_revision_id`, `importer_membership_id`, `finalized_by_membership_id`, `finalized_at`, `version >= 1`. `CHECK period_end >= period_start`, `CHECK opening_balance + net_movement_amount = closing_balance`, partial `UNIQUE(tenant_id, physical_bank_account_id, file_sha256) WHERE status NOT IN ('cancelled','superseded')`. |
| `fin_bank_statement_lines` | `id`, `tenant_id`, `statement_id` (`FK fin_bank_statements`), `line_number >= 1`, `booking_date`, `value_date` (nullable), `signed_amount NUMERIC(18,2)` (`CHECK <> 0`), `description VARCHAR(500)`, `raw_reference VARCHAR(120)`, `normalized_reference VARCHAR(120)`, `canonical_transaction_id VARCHAR(120)` (nullable), `bank_movement_id` (nullable `FK fin_bank_movements`), `occurrence_index >= 1`, `duplicate_warning BOOLEAN`, `duplicate_review_status IN ('none','pending','accepted','rejected')`, `duplicate_reviewed_by_membership_id`, `duplicate_review_reason`. `UNIQUE(tenant_id, statement_id, line_number)`, partial `UNIQUE(tenant_id, bank_movement_id) WHERE bank_movement_id IS NOT NULL`, partial `UNIQUE(tenant_id, physical_bank_account_id, canonical_transaction_id)` *(store denormalized `physical_bank_account_id` bound via composite FK to `fin_bank_statements(tenant_id, id, physical_bank_account_id)` for fast active-row uniqueness!)*. |
| `fin_bank_matches` | `id`, `tenant_id`, `statement_id` (`FK fin_bank_statements`), `match_kind IN ('one_to_one','one_to_many','many_to_one','erp_offset_pair')`, `matched_amount NUMERIC(18,2)`, `notes VARCHAR(500)`, `matched_by_membership_id`, `matched_at`, `released_by_membership_id` (nullable), `released_at` (nullable), `release_reason VARCHAR(500)`. `CHECK (released_at IS NULL) = (released_by_membership_id IS NULL)`. |
| `fin_bank_match_links` | `id`, `tenant_id`, `match_id` (`FK fin_bank_matches`), `side IN ('statement','journal')`, `statement_line_id` (nullable `FK fin_bank_statement_lines`), `journal_line_id` (nullable `FK fin_journal_lines`), `signed_amount NUMERIC(18,2)` (`CHECK <> 0`), `released_at` (nullable). `CHECK` XOR between `statement_line_id` and `journal_line_id`. Partial unique indexes `uq_fin_bank_match_links_active_stmt_line` & `uq_fin_bank_match_links_active_je_line` `WHERE released_at IS NULL`. |
| `fin_bank_statement_revisions` | Append-only immutable snapshots: `id`, `tenant_id`, `statement_id`, `revision_number >= 1`, `action IN ('finalized','reopened')`, `statement_opening`, `statement_closing`, `book_closing`, `adjusted_statement`, `adjusted_book`, `unexplained_difference`, `snapshot_json JSONB`, `snapshot_sha256 CHAR(64)`, `actor_membership_id`, `reason VARCHAR(500)`, `supersedes_revision_id`, `created_at`. `UNIQUE(tenant_id, statement_id, revision_number)`. Trigger rejects `UPDATE`/`DELETE`. |
| `fin_bank_recon_commands` | Durable idempotent command log mirroring `fin_payment_commands`: `id`, `tenant_id`, `actor_user_id`, `operation`, `idempotency_key`, `request_digest`, `response_status`, `response_body JSONB`, `statement_id`, `created_at`. `UNIQUE(tenant_id, actor_user_id, operation, idempotency_key)`. |

**Downgrade safety:** Fails closed if any of the 7 tables contain rows; drops triggers, RLS policies, and tables cleanly only on an empty schema.

### 16.5. Proposed REST API Contracts (`/api/v1/finance/bank-recon/*`)

All responses use exact decimal strings, ISO dates, `expected_version` optimistic concurrency, `Idempotency-Key` on mutations, `403` on missing permissions, `404` on cross-tenant IDs, `409` on conflicts/cutoffs/duplicates/stale versions, and `422` on validation/sum mismatches.

| Method & Path | Permission | Purpose |
|---|---|---|
| `GET /bank-recon/accounts` | `finance:bank_recon:read` | List mapped bank accounts (`account_kind='bank'`), `finalized_through_date`, baseline status, latest statement |
| `POST /bank-recon/accounts/{account_id}/baseline` | `finance:bank_recon:import` | Set explicit opening reconciliation baseline (first-statement preflight) |
| `POST /bank-recon/statements/preview` | `finance:bank_recon:import` | Multipart CSV preview & validation (zero DB writes) |
| `POST /bank-recon/statements` | `finance:bank_recon:import` | Confirm & persist staged/validated statement (`Idempotency-Key`) |
| `GET /bank-recon/statements` | `finance:bank_recon:read` | Paginated statements list (filters: `account_id`, `status`, `period_from`, `period_to`) |
| `GET /bank-recon/statements/{id}` | `finance:bank_recon:read` | Statement detail, signed summary bridge, counts, revision metadata |
| `POST /bank-recon/statements/{id}/cancel` | `finance:bank_recon:import` | Cancel unfinalized statement draft (`expected_version`, `Idempotency-Key`) |
| `GET /bank-recon/statements/{id}/lines` | `finance:bank_recon:read` | Paginated statement lines (filter: `match_status`, `duplicate_status`, `q`) |
| `POST /bank-recon/statements/{id}/lines/{line_id}/duplicate-review` | `finance:bank_recon:match` | Accept/reject duplicate-warning line with reason/evidence |
| `GET /bank-recon/statements/{id}/candidates` | `finance:bank_recon:read` | Ranked read-only ERP GL line suggestions + full unmatched ERP bank lines |
| `POST /bank-recon/statements/{id}/matches` | `finance:bank_recon:match` | Create exact `1:1`, `1:N`, or `N:1` match group (`expected_version`, `Idempotency-Key`) |
| `POST /bank-recon/statements/{id}/matches/{match_id}/unmatch` | `finance:bank_recon:unmatch` | Release active match group on unfinalized statement with reason |
| `POST /bank-recon/statements/{id}/submit-review` | `finance:bank_recon:import` | Transition `validated → in_review` (requires zero hard errors) |
| `POST /bank-recon/statements/{id}/finalize` | `finance:bank_recon:finalize` | Atomic finalize + snapshot + advance `finalized_through_date` (SoD enforced) |
| `POST /bank-recon/statements/{id}/reopen` | `finance:bank_recon:reopen` | Latest-first reopen with reason + independent approver |
| `GET /bank-recon/statements/{id}/revisions` | `finance:bank_recon:read` | Append-only finalized/reopened snapshot history |
| `GET /bank-recon/statements/{id}/export` | `finance:bank_recon:export` | Formula-safe CSV export (`5,000`-row cap, Redis 10/300s, committed audit) |

### 16.6. Frontend Design Plan Only (No Code Yet)

- **Navigation:** Finance sidebar item `Bank Reconciliation` gated on `finance:bank_recon:read` (hidden without permission).
- **Routes:**
  - `/finance/bank-reconciliation` — bank accounts summary cards (`finalized_through_date`, currency, unmatched counts), statements list, `Import Statement` action.
  - `/finance/bank-reconciliation/import` — guided 3-step CSV import (select bank account + explicit date format + column mapping → server preview with row-level errors & duplicate warnings → confirm with `Idempotency-Key`).
  - `/finance/bank-reconciliation/[id]` — split reconciliation workspace: left pane statement lines, right pane unmatched/suggested ERP bank GL lines, sticky exact-sum selection bar (`BigInt` minor-unit math, never float), signed BRS bridge panel (`Adjusted Statement` vs `Adjusted Book` vs `Unexplained Difference`), duplicate-review drawer, revision history tab, `Submit for Review` / `Finalize` / `Reopen` typed-confirmation dialogs, CSV export.
- **UI guarantees:** Reuse R1/R2 design-system tokens/components, Light & Dark modes, `>= 44 px` mobile controls at `390 px` (stacked card panes + tabbed switch instead of horizontal scroll), dynamic ISO currency, tenant-scoped query keys cleared on same-tab org switch, `409` reload banner preserving unsaved notes on business-rule errors, keyboard navigation + Escape focus return, zero client-side financial recalculation overwriting server totals.
- **Linked-detail RBAC:** ERP GL line drilldowns show `Journal #` link only with `finance:journals:read` and payment link only with `finance:{receipts,supplier_payments}:read`.

### 16.7. Test & Security Matrix (B1–B10) & Decisions Requiring Approval

**Test Matrix:**
- **Unit:** CSV parsing (`YYYY-MM-DD`/`DD/MM/YYYY`/`MM/DD/YYYY`, signed vs debit/credit, invalid scale/UTF-8/size/row-cap), balance identity, bridge signs, all 14 scenarios, `duplicate_warning` occurrence numbering, `snapshot_sha256` determinism.
- **API & Contract:** All 17 endpoints, exact RBAC matrix for all 7 permissions (Admin + custom roles + denied viewer), SoD (`importer != finalizer`, `matcher != finalizer`, `finalizer != reopener`), `Idempotency-Key` replay/conflict, `expected_version` `409`, CSV formula escaping + `4999/5000/5001` + Redis `429`, OpenAPI/TS strict contract diff.
- **Live PostgreSQL (`app_runtime` `NOBYPASSRLS` + `FORCE RLS`):** Upgrade `0022 → 0023`, empty downgrade & re-upgrade, populated downgrade fail-closed, missing tenant context, cross-tenant FK & direct SQL denial, DB trigger backstop rejecting direct tampered inserts/updates/deletes into finalized bank dates, all **7 deterministic barrier races × 2 orderings × 20 iterations** (280 runs, zero sleeps).
- **Frontend & Live Chromium:** Light/Dark `1920/1440/1280/390`, `0` overflow, `>= 44 px` mobile controls, same-tab org switch cache reset, double-click safety, Scenarios 1–14 UI tie-out.

**Decisions Requiring Explicit User Approval Before Implementing `3D-3d`:**

| # | Decision | Recommended Default | Alternative / Risk |
|---|---|---|---|
| D1 | **First-statement opening baseline** | Require explicit `POST .../baseline` when `opening_balance != book_balance(period_start - 1)` with enumerated prior uncleared items | Allowing unexplained opening differences masks historical misstatements |
| D2 | **Statement period gaps** | Hard-block gaps between consecutive statements (`next.period_start == prior.period_end + 1 day`) | Allowing gaps breaks continuous balance proof across months |
| D3 | **Finalize SoD for small orgs** | Strictly enforce `importer/matcher != finalizer` and `finalizer != reopener` (no Admin override in initial release) | Adding an opt-in `allow_self_finalize` org setting increases fraud/error risk |
| D4 | **Internal reversal pair (`erp_offset_pair`)** | Include explicit reviewed `P <-> R` same-payment offset pairing (zero bank lines) to cleanly resolve bounced/voided entries that never hit the bank statement | Leaving unmatched offsets forever clutters carry-forward queues |
| D5 | **CSV import storage & size cap** | Synchronous import, `2 MB` / `5,000` rows max, store `file_sha256` + parsed lines only (discard raw CSV bytes after commit) | Retaining raw CSV requires encrypted object storage & retention policy |
| D6 | **Single functional currency & deferred scope** | Defer multi-currency bank accounts, live bank feeds/Plaid/AA, auto-posting bank fees/interest, payment initiation, cheque transit states, partial matching, tolerance plugs, and AI fuzzy matching | Keeps initial `3D-3d` auditable, exact, and low-risk |

**Retained Adoption Gates:** **Qualified CA review** and **Delivery/COGS** remain mandatory before real business adoption. No statutory compliance claim is made.

### 16.9. Approved Decisions (D1–D6), Mandatory Amendments (A1–A10) & Audit Additions

**Status:** Approved for **BACKEND ONLY** implementation (no frontend, local DB upgrade, demo rebuild, or Delivery/COGS).

- **D1–D6 Approved:** Explicit opening baseline (`POST .../baseline`), hard-blocked period gaps, strict SoD (`importer/matcher != finalizer`, `finalizer != reopener`, zero Admin bypass), explicit reviewed `erp_offset_pair` (`P <-> R` same-payment only), synchronous `2 MB` / `5,000`-row CSV import discarding raw bytes after commit, and single functional currency with deferred scope (multi-currency, live feeds, auto-posting fees/interest, payment initiation, cheque transit, partial matching, tolerance plugs, AI fuzzy matching).
- **A1–A10 Mandatory Amendments:**
  - **A1 (Opening baseline):** Validate `opening_balance` against prior book balance + explicit non-duplicate prior outstanding items; zero auto-balancing JEs; reject unexplained differences.
  - **A2 (Continuity):** Disjoint consecutive periods per `(tenant_id, physical_bank_account_id)`; verify carry-forward & zero double counting of cleared items.
  - **A3 (Duplicate protection & payment joining):** Scope file `SHA-256` & `canonical_transaction_id` per `(tenant_id, bank_account_id)`; statement import **reads/joins** existing `fin_bank_movements` without inserting competing rows that could block legitimate payments; Tier 1 matches on `bank_movement_id` or `canonical_transaction_id`; twins require explicit review; retries preserve protection.
  - **A4 (Matching integrity):** Exact `1:1`, `1:N`, `N:1` only; zero partial/tolerance; enforce direction, currency & account; prevent line reuse; read-only suggestions never auto-confirm; full audit; zero GL journals.
  - **A5 (Internal reversal pairs):** Reviewed `erp_offset_pair` strictly for original `P` + exact reciprocal `R` of the **same payment** (same tenant, account, currency, opposite equal amounts, neither bank-matched); reject unrelated equal-value entries; preserve history across periods.
  - **A6 (Reconciliation accuracy):** `Decimal` / `NUMERIC(18,2)` only; exact `0.00` variance required for finalize plus zero unresolved bank-only items/duplicate reviews/invalid matches; missing data never becomes `0.00`; display all 4 buckets separately.
  - **A7 (Finalize & reopen):** Strict SoD with zero Admin bypass; reopen requires reason + latest-first; immutable `fin_bank_statement_revisions`; recompute effective cutoff after reopen.
  - **A8 (Bank posting cutoff & account protection):** Protect **all** bank GL posting paths — `finance/posting_service.py` (`post_journal_entry`, `reverse_journal_entry`, `post_system_journal_entry`), **`ar/invoices_service.py:post_exact_reciprocal_reversal_je`**, manual/opening/receipt/supplier-payment/reversal — with shared/exclusive advisory fence + PostgreSQL trigger backstop. Block unsafe deactivation, deletion, or remapping of GL accounts (`coa_service.py`) and payment accounts (`accounts_service.py`) referenced by `fin_bank_account_guards` or finalized statements.
  - **A9 (CSV security):** Enforce `2 MB` while reading uploads & `5,000` rows max (`4,999`/`5,000` accepted, `5,001` rejected); strict UTF-8 BOM/CRLF/quoted CSV parsing; explicit date format; reject excess scale without silent rounding; formula-safe exports with Redis `10/300s` rate limiting & committed audit; discard raw CSV bytes.
  - **A10 (Retry & tenant safety):** Durable `Idempotency-Key` replay/conflict (`fin_bank_recon_commands`), auth recheck before replay, lost-response safety, `expected_version` `409`, strict tenant isolation across reads/writes/exports.

*Qualified CA review and Delivery/COGS remain mandatory adoption gates before real business use.*
