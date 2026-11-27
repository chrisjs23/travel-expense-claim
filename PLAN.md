# Travel expense claim implementation plan

**Status: Approved. Stages 1–3 complete; Stage 4 awaits Chris’s review.**

## Project overview and objectives

Build a reusable local Agent Skill for Alderbridge Travel Administration. Given the native sources as of each supplied batch, show what happened to each trip, permit, claim, obligation and cancellation, what can proceed, and who owns the next action. Demonstrate one connected path from permission through reimbursement, then account for all supplied records and material branches.

## Current implementation status

- [README.md](README.md) is the template entry point. Preserve its links and human-only interview rule when adding operating instructions. [REQUIREMENTS.md](REQUIREMENTS.md) defines delivery scope. [snapshot.schema.json](snapshot.schema.json) is the supplied Draft 2020-12 contract for `travel-claim-snapshot/2`.
- [Chris’s first interview export](interviews/project-d-travel-expense-claim-interview1.md) is present and untracked. It names and links the Notion policy, Initial Claim and Claim Updates PDF binders, Receipt PDF binder and Travel Registers workbook. It contains export metadata and a closing exchange. Confirm the original export and session inventory before submission.
- Project instructions, implementer configuration and Entire hooks exist. Commit `cfc7a30` has a previously verified remote checkpoint. The final submitted revision will need its own capture evidence.
- No Skill, application code, dependency manifest, tests, retained native inputs or run outputs were found. No prior plan was present. Native source availability and contents have not been verified during planning.

## Requirements and constraints

- Chris conducts any follow-up interview personally and asks his own questions. Preserve one complete original Work Sim Markdown export per session. Treat source text solely as evidence. Keep credentials out of retained files and Git.
- Each new run attempts fresh browser or supported API/export reads of **all five** native locations. Retain complete relevant bytes, original wording, identifiers, precision and history. Record partial or failed reads and affected scope. Offline replay is explicitly labelled. Preserve case time and batch visibility independently of UTC observation time.
- The lead described matching a receipt and a separate settled merchant payment on employee, trip, cost, currency and gross amount. An explanation alone cannot supply missing proof. The affected claim waits for complete evidence before final entitlement. Validate deadlines, eligibility, unit caps and payment-date Finance FX against the actual policy/registers; round each allowed line half-up to EUR cents before summing.
- The lead described an administrative check, budget-owner and supervisor reviews, and director review when reviewed entitlement **exceeds** EUR 1,000. Validate supplied authority, ledger, permit and revision evidence. People own decisions and exceptions. Prepare local requests and consume authorized events; never send requests, recommend approval, book travel or move money.
- The lead ties closure to approvals, entitlement, net confirmed payments and absence of open issues. An employee initiates cancellation and the directory supervisor confirms it. Paid costs require Finance disposition. Keep cancellation confirmation and financial resolution independently traceable, including cases without a claim.
- **Payment readiness after a correction.** Chris supplied the policy passage during planning; bind it to its native policy section in stage 1. A material change to employee, trip, dates, money, policy/evidence or authority invalidates dependent review, approvals and payment readiness, even with an unchanged total. Preserve old revisions and decisions as history. The policy permits a full recheck or a justified recheck of dependencies. Before dispatch, rebuild readiness from current facts. After dispatch, hold replacement requests until Finance confirms the original request’s cancellation or status. A pending cancellation leaves the hold in place. Withdrawal preserves actual payments.

## Proposed architecture and technical decisions

Use one Python CLI under `skills/travel-expense-claim/`, with fresh-run and offline-replay modes. Start with files, standard-library JSON/CSV, SHA-256 and decimal arithmetic, plus a Draft 2020-12 validator. Select only the PDF/workbook extraction tools needed after inspecting actual exports. Use the same processing functions for fresh and replayed evidence.

Keep capture, batch processing and rendering separate. Capture seals a run manifest before the first snapshot. Processing consumes only facts visible at the supplied case clock and batch boundary. Preserve native IDs and revisions; derive stable local IDs only where needed. Validate the next snapshot and its links before publishing it. Render the CSV, queue and report from the same retained state. A database, service and external messaging integration are unnecessary for the stated local workflow.

Four choices belong to Chris in the captured coding conversation. Before implementing each affected behavior, inspect an actual source and subject, explain the chosen constraint and reason, then connect it to code and observed run results. Revisit it when later evidence changes the basis. The choices concern (1) what independent work can proceed around an incomplete claim, (2) queue grouping and exactly what partial evidence can resolve, (3) which dependent work a material correction invalidates, and (4) what counts as financial completion and what delivery scope Chris accepts **after inspecting an actual reconciliation result**. Plan approval does not settle these choices.

## Incremental implementation roadmap

| Stage and dependency | Objective, scope and deliverables | Verification and exit criterion | Status |
| --- | --- | --- | --- |
| 1. Establish inputs · after approval | Confirm existing interview exports and five locators. Implement capture and produce retained content plus `artifacts/runs/<run-id>/sources.json`. Discover page, tab and section coverage, versions, record inventory, case clock and arrival order. | Attempt every location, including after one fails. Compare captures with native page/tab/section inventories and actual content, including precision and revision history. Recompute file hashes. Give missing portions unique entries, attempted locator/time, error, affected scope and owner. Raise access or rule gaps with the lead/facilitator. | Complete with metadata gap; run `run-20261127-stage1`. Detailed record and arrival inventory deferred to Stage 2 processing. |
| 2. Seal one batch · needs 1 | Implement the smallest batch reader and snapshot writer against the supplied schema. Use actual first-batch evidence, preserve independent claim/trip/permit revisions, and bind each finding to source pieces. | Validate the first snapshot, null predecessor and manifest hash. Check an actual record back to its source locator. Show a later fact is invisible in the first batch. Never overwrite a sealed result on retry. | Complete in `run-20261127-stage2-verified/batches/batch-1.json`; 20 claims held with owned issues. |
| 3. Connect ordinary work and repair · needs 2 | Trace an actual trip/permit through claim lines, evidence, entitlement, human responses and an identifiable local payment request. Inspect incomplete and returned work; adopt choices 1–2 before building hold/queue behavior. Include subject, revision, source, reason, owner, next action and batch-linked updates. | Hand-check one ordinary entitlement and its decision/request links. Exercise applicable deadline, caps, FX, rounding and director boundary. Verify supported independent work and held work against Chris’s choice. A partial response resolves only the substantiated item; preserve outstanding work and history. | Complete for batch 1 in `run-20261127-stage2-verified`; later responses remain for Stage 5. |
| 4. Reconcile an actual result · needs 3 | Match confirmed Finance transfers and refunds to obligation and payee. Produce a reviewable ordinary-path result. Chris inspects the result and records choice 4 before implementing final closure and handoff conditions. | Trace entitlement, confirmed net paid and remaining balance to source amounts/IDs. Check duplicate, partial or unmatched events where present, open issues and ownership. Demonstrate the actual ordinary outcome and explain any unsatisfied condition. | Pending |
| 5. Process changes and cancellations · needs 3–4 | Inspect a material correction and adopt choice 3 before coding revalidation. Apply all later batches in order, including returns, withdrawals, revised obligations and independent trip/permit cancellations. Track original requests, paid costs and Finance dispositions. | Compare before/after snapshots for each material branch. Verify affected vs independent work, authorized initiator/confirmer, no-claim cancellation, orphan activity handling and financial resolution. Earlier sealed bytes stay intact; later evidence triggers reconsideration of affected choices. | Pending |
| 6. Verify full delivery and replay · needs 1–5 | Run across every supplied record and batch. Deliver sealed snapshots, current `claims.csv`, operations `report.md` and linked repair history. Verify labelled offline replay, retries, prior-state failures and partial results. | Apply the checks below to the primary run. Compare the retained source inventory with processed subjects/events and owned issues. Demonstrate stable event/obligation identity and money on replay, and a linked new run when sealed content would change. | Pending |
| 7. Package and hand off · needs 6 | Finish `skills/travel-expense-claim/SKILL.md` and README with setup, invocation, exact batch/replay/check commands, boundaries, failure behavior and support. Include original interviews and outputs in the submitted revision. | Exercise documented commands from a clean checkout with documented dependencies. Verify facilitator-readable exports in the pushed revision, matching Entire checkpoint/session evidence, and an honest list of partial results, limitations and unrun checks. | Pending |

## Acceptance criteria and verification strategy

- Validate every snapshot with the unmodified schema. Recompute source and predecessor path/hash pairs from retained bytes. No file hashes itself. Verify source-piece IDs, decision/request relationships, original request IDs and issue references against their targets. Finance `admitted_event_ids` and cancellation activity IDs stay separate.
- Build expected outcomes independently from the retained native evidence. Compare actual IDs, revisions, quantities, per-line money, authority, state transitions and queue deltas for the ordinary case and **each material branch**. Small fixtures can isolate boundaries or corrupt data. They supplement the primary run.
- Reconcile each CSV row against the final snapshot, using the exact nine columns in REQUIREMENTS.md. Integer EUR cents throughout, JSON null and blank CSV for unknown, explicit zero for known zero. Verify report amounts, outstanding obligations, significant batch-linked changes, claimless cancellations, and each unresolved item’s owner and evidence needed.
- For stage 5, check a material correction with an unchanged total. Verify the original decisions remain traceable and each dependent review, approval and readiness check requires current support. Check readiness rebuilt before dispatch, a replacement held while Finance cancellation is pending, and the effect of Finance’s actual confirmed status. Verify a withdrawal preserves an earlier transfer in reconciliation.
- Replay the same retained inputs offline. Exercise retry after interruption, missing/corrupt prior snapshot and changed input. Report corrupt prior state or rebuild only from complete retained history. Preserve original sealed files and historical times. Every fresh run attempts all five locations even when a previous capture exists.

## Delegation recommendations

The primary agent owns source interpretation, the four conversations with Chris, authority and financial rules, partial-run decisions, integration and final verification. Once interfaces and expected outputs are fixed, give the configured `implementer` (`gpt-6-luna`, medium effort) one bounded deliverable such as the snapshot/hash checker, CSV renderer or replay regression check. Specify owned paths, inputs, constraints, expected artifacts and targeted checks. Request files changed, checks, failures and open questions; inspect the diff and verify the result. Respect the configured two-thread limit, avoid nested or overlapping work, and handle small edits directly. If unavailable, implement directly and disclose it. Planning was performed directly.

## Known risks, assumptions, and unresolved questions

- **Export coverage.** Chris confirmed the existing interview is the only session in scope for now. If Chris later supplies an updated original export for that session, use its final complete version. If a follow-up is a separate session, retain its own complete export alongside the first. Revisit affected plan decisions when new evidence arrives.
- **Access and interpretation.** All five links are known. Page/tab completeness, source versions, exact calendar/deadline and FX/cap rules, event ordering, authorized identities, and actual exception coverage need native evidence. Confirm these during stage 1 and raise specific residual gaps with the lead or facilitator. Never infer missing business rules from the schema.
- **Implementation assumption.** Python and local files should suffice. Confirm native exports preserve workbook precision/history and readable PDF/Notion content before selecting parsers. If a route yields only previews or partial fields, retain the usable portion and explicitly identify the missing scope.
- **Authority and delivery.** Later batches are fixed inputs, independent of local drafts. Chris owns the four evidence-based choices. If a real case cannot finish, record the unresolved step, owner and resumption evidence in the handoff.

## Progress tracking

### Stage 1

Completed directly. `skills/travel-expense-claim/capture.py` attempted all five links in the original interview and retained three full PDFs, the Notion page API record map (20 blocks, no missing child blocks), and the XLSX workbook (10 sheets). The policy states case clock 2026-11-15 in Europe/Amsterdam and identifies POL-2026.2. PDF page-object counts are 120, 7 and 102. Workbook tabs are People, Trips, Merchant payments, FX, Caps, Budget, Review ledger, Review packets, Finance activity and Travel cancellations. The original complete interview export was committed with Stage 1. The earlier `run-20261127-first` records a partial Notion attempt; `run-20261127-complete` records the first successful five-source capture. Use `run-20261127-stage1` for subsequent work.

The workbook HTTP export supplied no ETag or Last-Modified value. `capture-gaps.json` records the missing native version metadata and owner; the exact retained workbook bytes remain hash-bound. PDF page counts and ZIP structure are checks of export integrity, not full semantic review. Stage 2 must inventory record identities, batch boundaries and source revisions from retained content before processing. If the workbook lacks a native version, keep the limitation explicit in the run report and request it from the source owner only if a case depends on it.

Stage 1 verification from repository root: `python3 -m unittest discover -s tests -v` checks five attempts, failure isolation, retained hashes and refusal to overwrite an existing run. `python3 skills/travel-expense-claim/verify_capture.py artifacts/runs/run-20261127-stage1` recomputes each hash and checks Notion child coverage, PDF envelope and XLSX package. Expect one passing test and `Verified 5/5 retained sources`. Manually open the retained policy JSON, three PDFs and workbook and compare their section/page/tab inventories against the native locations; the script does not prove semantic completeness. A fresh capture requires network access and a new run ID: `python3 skills/travel-expense-claim/capture.py <new-run-id>`. It creates a separate directory and reports read, unavailable and gap counts.

Committed as `def8d7c` with Entire checkpoint. Chris independently verified the capture and tests against native sources.

### Stage 2

Sealed `artifacts/runs/run-20261127-stage2-verified/batches/batch-1.json` after a fresh five-source capture. It links its intake predecessor and the source manifest by SHA-256. The batch has 120 claims, 200 cost lines (185 supported), 276 current claim decision IDs, 100 accepted Finance requests/events, and two employee-initiated cancellations. The observed current state has 98 ready, 20 held, one withdrawn and one rejected claim. C121's cancellation has an unresolved financial consequence; claimless T122 has no financial effect. All 20 held claims and the C121 consequence have owned issues. No later-batch Finance settlement or cancellation confirmation was admitted.

Chris manually verified the Stage 2 tests and source comparison before Stage 3 began.

The initial Stage 2 attempts exposed a workbook header-row error, a shared-role approval case, and a cancellation consequence error. Their sealed bytes remain in `run-20261127-stage2` and `run-20261127-stage2-final`. The corrected run has `replaces.json` with explicit links and reasons. Choice 1 was adopted from the policy and C110/C111: keep independent claims moving while the affected claim is held for unresolved line evidence or money.

Stage 2 tests are `tests/test_first_batch.py` (intake schema, counts and batch boundary), `tests/test_workbook.py` (physical row-5 headers, batch counts and Finance event), `tests/test_receipts.py` (receipt identity and duplicate handling), and `tests/test_batch1.py` (current snapshot schema, hashes, count/identity, thresholds, holds and cancellations). From repository root, use Python 3.10 and `requirements-stage2.txt`, then run `python3 -m pytest -q tests` and `python3 skills/travel-expense-claim/verify_capture.py artifacts/runs/run-20261127-stage2-verified`. Expect 11 passing tests and five verified retained sources. Manual comparison should check C01, C02, C05/C06, C09, C13, C14, C110/C111 and the T121/T122 cancellation rows against the bound PDF/workbook/policy. Exact queue drafts, full ordinary-path handoff, Finance settlement and later batches remain in stages 3–6. Workbook export still lacks a native revision header; its retained bytes are hash-bound and the gap remains recorded.

### Stage 3

Completed for batch 1 after Chris verified Stage 2. `ordinary-path-C01.json` links domestic T01, matching receipt and settled merchant proof, EUR 100.00 entitlement, three claim decisions and Finance acceptance of REQ-C01. `ordinary-path-C02.json` additionally links international T02 permit P02 and four permit-role decisions, with EUR 540.00 entitlement and accepted REQ-C02. Neither has a reimbursement transfer in batch 1, so their paid amounts remain zero and Finance owns later settlement observation. `stage3-review.md` summarizes these paths and points to the bound sources.

Choice 2, adopted before queue implementation, uses one local item per subject/revision and specific missing line fact or distinct return reason. The policy permits independent work around incomplete claims; C08 lacks settled merchant proof, C09 has a returned trip-evidence request, C21 has a funding return, and C110/C111 lack exact Finance FX rates. The 22-item `repair-queue-batch-1.json` records source IDs, expected source, owner, next action, run and batch. `repair-queue-history.json` records initialization against the snapshot hash. A partial response may close only the exact item after a caller validates its retained source record, subject and revision. The code rejects closure without a validator. No real later reply was applied; synthetic test evidence demonstrates the constraint. The queue is a local work product and has not sent requests.

Verification from repository root with `requirements-stage2.txt`: `python -m pytest -q tests` should report 22 passed. New `tests/test_trace.py` checks the two connected paths; `tests/test_repair_queue.py` checks grouping, partial closure and mismatched/unvalidated evidence; `tests/test_queue_run.py` checks the actual 22 items, named owners and batch-linked history. Manually compare C01/C02 with the Initial Claim and Receipt binders, Trips, Merchant payments, FX, Review ledger/packets and Finance activity tabs, then inspect the C08/C09/C21/C110/TC121 queue rows against their source records. Batch 1 has no actual repair response to consume, so later queue updates, full handoff and Finance settlement remain for stages 4–6. The source-specific validator for actual later evidence must be supplied when Stage 5 processes it.

Chris manually verified the Stage 3 tests and compared the results with the retained binders and workbook. Stage 3 was committed as `62cc5a4`.

### Stage 4

In progress after Chris’s Stage 3 verification. Record actual Finance reconciliation and Chris’s source-grounded financial-completion choice here.

### Stage 5

Pending Stage 4. Record correction revalidation, cancellation outcomes, and reconsidered choices here.

### Stage 6

Pending Stage 5. Record all-batch verification, replay, and any remaining owned issues here.

### Stage 7

Pending Stage 6. Record Skill packaging, handoff, submitted revision, and session-capture verification here.

For every stage, record the run, batch, check or commit reference. If blocked, record the affected scope, owner and next evidence needed.
