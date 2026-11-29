# Travel expense claim implementation plan

## Agent checklist for the current correction

Start from commit `f8e8e7d` and its [four-batch primary run](artifacts/runs/run-20261128-final-primary/report.md). Use the [assignment](REQUIREMENTS.md), [original interview](interviews/history/project-d-travel-expense-claim-interview2.md), and [retained native inputs](artifacts/runs/run-20261128-final-primary/retained/) to establish expected behavior. The sibling reference implementation is a comparison aid. Derive each result from the records. Keep case IDs and expected totals in tests. All module names below are under [skills/travel-expense-claim/](skills/travel-expense-claim/).

### Stage 1. Reproduce the baseline and capture the failures

- [x] Start the implementation session in the candidate repository. Check `git rev-parse --show-toplevel`, the current revision, and `entire status --json`. Verify that Entire lists the active coding session. Use the existing checkpoint for earlier decisions and the new session for decisions Chris makes during this work.
- [x] Follow [README setup](README.md#setup). Run the commands below before adding tests. Record the test count, replay result, and ancestry. The baseline has 149 passing tests and four business snapshots. The intake file is a workpaper.

  ```bash
  PYTHONPATH=skills/travel-expense-claim .venv/bin/python -m pytest -q tests
  .venv/bin/python skills/travel-expense-claim/verify_run.py run-20261128-final-primary --replay
  .venv/bin/python skills/travel-expense-claim/verify_ancestry.py artifacts/runs/run-20261128-final-primary
  ```

  At `f8e8e7d` the suite passed all 149 tests. Offline replay reproduced four business snapshots byte for byte, covering 121 claims, 203 costs and receipts, 219 Finance events, eight cancellation events and 16 issues. All 13 runs in the ancestry verified back to `run-20261127-stage2-verified`. The checkout had an existing edit to this checklist. Entire identified session `01a22530-811c-7bb3-8991-eca3e24848cf` through the caller environment and its transcript grew during verification, although the repository summary showed `exited`.

- [x] Extend the scratch-run tests in `tests/test_strict_decisions.py` and `tests/test_payment_proposals.py`. Change one fact per test. Move C01's supervisor reply one minute before Administration. Remove only `DW-D-2` from C02's Administration reply. Clear the budget owner's position from C06's director packet. Add a second settled transaction with a distinct ID matching C03's expense.
- [x] Pass each altered input through the normal batch processor. Assert an owned finding, its source or decision ID, and absence of an accepted request for the affected claim. Assert that a valid independent claim still proceeds. Demonstrate that all four new tests fail for the expected reason on the baseline. Keep the submitted inputs and snapshots sealed.

Before production edits, all four one-fact scratch runs still accepted the affected request. The failures were `REQ-C01` with the supervisor one minute before Administration, `REQ-C02` with only `DW-D-2` removed, `REQ-C06` with the director packet’s budget-owner position cleared, and `REQ-C03` with a second settled transaction for COST-03. Each regression also checks an independent accepted request and the affected finding. The four failures were reproduced again using the final tests against the modules archived from `f8e8e7d`.

### Stage 2. Correct expense evidence and reimbursement eligibility

- [x] In `eligibility.py`, `batch1.py`, and `later_batches.py`, use one merchant-matching routine for original and revised lines. Match employee, trip, cost, receipt, currency, gross amount, and settled status. Zero or multiple qualifying transactions create an owned hold. Retain the receipt page, transaction ID, and applicable FX and cap references with the finding.
- [x] Calculate the documented expense and policy arithmetic separately from `allowed_cents`. Apply the permit and filing checks to each affected cost before totaling the claim. Verify any Finance exception against its actor, claim revision, cost, covered issue, and cancellation ID when applicable. Preserve the original finding and the evidence that resolved it. Use null for unknown entitlement, integer zero for a known exclusion, and a blank CSV field for null.
- [x] In the prior-cost check, search retained obligations by cost and original request across claims. Verify the relationship and settled amount before excluding a prepayment. An omitted or conflicting relationship leaves the repeated cost with Finance for reconciliation.
- [x] Run the original and revised claims through the processor. Verify C10 retains €90 of arithmetic and C25 retains €100, with unknown entitlement on both. C114 retains €20 and C117 retains €40 of supported lines within unknown claim totals. C03's ambiguous-payment test now passes. Genuine C24 links the prepaid cost to `REQ-C03` and has €50 of new entitlement. Show Chris the C10 and C25 lines, CSV rows, and source evidence for the first review.

**Stage 2 reviewed by Chris.** Chris inspected the files from this run, confirmed the amounts and holds on the cited items, and authorized stage 3. The [corrected four-batch run](artifacts/runs/run-20261128-cost-eligibility/replay.json) uses the five primary source files with their original hashes and observation times. Its [claim rows](artifacts/runs/run-20261128-cost-eligibility/claims.csv) and [final line findings](artifacts/runs/run-20261128-cost-eligibility/batches/batch-4.json) give the following results.

| Native evidence and result | C10 r1 | C25 r1 |
| --- | --- | --- |
| Initial claim and receipt binder pages | Claim p. 10, COST-10. Receipt p. 5, R-COST-10. | Claim p. 24, COST-25. Receipt p. 14, R-COST-25. |
| Merchant payments in SRC-D-3 | Row 14, M-COST-10, EMP-01, T10, settled September 1, EUR 90.00 | Row 31, M-COST-25, EMP-01, T25, settled September 1, EUR 100.00 |
| Documented expense and policy arithmetic | EUR 90.00 transport × 1, no cap. FX-EUR. | EUR 100.00 transport × 1, no cap. FX-EUR. |
| Permit evidence | Trips row 15 gives first commitment September 1. Review ledger rows 33–35 approve P10 r1 on September 2. | Trips row 31 gives first commitment September 1. The review ledger contains no decision for P25 r1. |
| Reimbursement entitlement | Unknown, awaiting a cost-scoped Finance disposition from FIN-01 | Unknown, awaiting a cost-scoped Finance disposition from FIN-01 |

The matching and category rules are in retained POL-2026.2 blocks `a1c3c9d4` and `45952925`. International permits are covered by `af8aa581`, filing by `959359c1`, and prepaid obligations by `379e8009`. Block `22987498` is the source of the material-correction rule recorded during planning. [Retained policy](artifacts/runs/run-20261128-cost-eligibility/retained/policy.json)

```csv
claim_id,revision,trip_id,status,allowed_cents,paid_cents,balance_cents,next_owner,reason
C10,1,T10,held,,0,,FIN-01,Permit approval occurred after the first commitment
C25,1,T25,held,,0,,FIN-01,Permit approval missing or invalid
```

C114 keeps 2,000 supported cents and C117 keeps 4,000 within unknown totals. C24’s update on page 3 names C03. The EUR 200.00 conference cost matches the accepted original REQ-C03 and settlement F-C03-1. Its new entitlement is zero on COST-03 and 5,000 cents on COST-24. The scratch cases hold the repeated cost for Finance when the link is omitted or wrong or the prior settlement is partial. [Update binder](artifacts/runs/run-20261128-cost-eligibility/retained/claim-updates.pdf) · [Registers](artifacts/runs/run-20261128-cost-eligibility/retained/registers.xlsx)

Verification from the repository root:

```bash
PYTHONPATH=skills/travel-expense-claim .venv/bin/python -m pytest -q tests
.venv/bin/python skills/travel-expense-claim/verify_run.py run-20261128-cost-eligibility --replay
.venv/bin/python skills/travel-expense-claim/verify_ancestry.py artifacts/runs/run-20261128-cost-eligibility
```

The suite reported 167 passes and three open stage 3 approval failures on C01, C02 and C06. The C03 regression passed. Both the corrected and baseline runs reproduced byte for byte, and the seven corrected delivery outputs verified on retry. All four cash cutoffs and admitted event IDs matched the baseline. The configured implementer contributed the four regression tests and the prior-cost check. The primary agent integrated the changes and verified the results.

The local skill scanner (2.0.13) exited 1. Its high finding at `capture.py:109` is the existing fresh-capture pagination loop. It stops on an empty or repeated cursor, with no fixed limit on distinct cursors. Fresh capture remains scheduled for stage 6. The medium findings at `capture.py:137` and `capture.py:179` are the source reads, and those in `batch2.py`, `later_batches.py`, `prior_cost.py` and `verify_run.py` are local request-dictionary lookups. The two low findings concern ignored bytecode caches at `__pycache__` and `scripts/__pycache__`. The informational finding concerns the existing license field omission in `SKILL.md`. No external service participated in this replay.

### Stage 3. Validate decisions and events consistently at every arrival

- [x] In `batch1.py`, `batch2.py`, and `later_batches.py`, identify the separate paths for claim revisions, review replies, cancellations, and Finance events. Keep the existing commands and have them call shared admission rules. Filter by arrival batch and the Amsterdam case clock before consulting other rows, including Finance acceptances used to validate a decision.
- [x] Reuse `permit.py`, `revision_review.py`, and `review_context.py` to validate the subject and revision, actor and role, source versions, packet costs and travel basis, budget references, director's budget-owner position, and concrete repair request on a return. Keep conflicting or invalid replies visible with the reason. Record the calculated claim amount separately from any amount actually supplied to the reviewer.
- [x] Enforce dependent review order. Preserve valid same-batch, equal-time arrivals and C04's combined budget-owner/supervisor reply. Check the source-version set against the retained records. If the meaning of `DW-D-2` or a reviewer-visible amount still lacks authority in Chris's sources, record the specific question and owner. Chris conducts any stakeholder follow-up.
- [x] Apply the same Finance prerequisites to acceptance, partial settlement, failure, authorized retry, cancellation, refund, adjustment, and resolution in every batch. Bind each effect to the original request and actor. Redelivering an identical event leaves money unchanged. A conflicting delivery retains the first admitted event and opens a Finance issue.
- [x] Run the three decision mutations from stage 1 alongside genuine C01, C04, C05, and C06. In separate fixtures, move a review, failure, refund, and cancellation request to a later batch. Compare the earlier business state field by field and verify that the moved event takes effect only after its arrival and prerequisites. Account for new run IDs and source hashes when comparing independently sealed fixtures.

**Stage 3 review.** The new four-batch replay uses the five files Chris reviewed at stage 2. Their hashes and observation times match. The three batch commands now use the same rules for new runs. A review that arrives in the same batch after an actual Finance acceptance is retained as an issue. A future or unadmitted acceptance cannot invalidate an earlier review. [Replay record](artifacts/runs/run-20261128-arrival-admission/replay.json) · [Stage 3 report](artifacts/runs/run-20261128-arrival-admission/report.md)

| Claim | Native batch 1 evidence | Isolated mutation result |
| --- | --- | --- |
| C01 | The three reviewers approved at 12:00 UTC on September 3. Finance accepted EUR 100.00 under REQ-C01. | Moving the supervisor one minute before Administration held C01 and prevented acceptance. |
| C02 | Administration cited all three source revisions in Review ledger row 13. Finance accepted EUR 540.00. | Removing only DW-D-2 held C02 and prevented acceptance. |
| C04 | Row 20 records one response from LEAD-01 for both budget owner and supervisor. Finance accepted EUR 100.00. | The combined response satisfied both roles. |
| C05 and C06 | C05 had EUR 1,000.00 and three approvals. C06 had EUR 1,000.01 and four. DIR-01's C06 packet in row 27 gives the budget-owner position as “Approved”. | Clearing only that position held C06 and prevented acceptance. |

Each rejected decision retained its ID and a Travel Administration owner. A separate claim still obtained Finance acceptance in each test. The threshold and packet checks use the original interview and policy blocks `af8aa581`, `9a148fb7` and `8d4b4e6a`. [Interview](interviews/history/project-d-travel-expense-claim-interview2.md) · [Retained policy](artifacts/runs/run-20261128-arrival-admission/retained/policy.json) · [Workbook](artifacts/runs/run-20261128-arrival-admission/retained/registers.xlsx) · [Batch 1](artifacts/runs/run-20261128-arrival-admission/batches/batch-1.json)

Four independently sealed pairs compared all earlier business fields. Only the run ID, manifest link, workpaper link and predecessor link were excluded from comparison. Delaying C21's budget-owner return to batch 2 reopened its funding review there. Delaying F-C17-1 to batch 3 allowed the retry only after the failed attempt. Delaying F-C20-2 to batch 4 left EUR 110.00 paid through batch 3, then the linked refund reduced it to EUR 100.00. Delaying TC122-requested to batch 2 admitted the initiation and its later-timed supervisor confirmation in that batch. Each pair kept C02 independent. [Cutoff fixtures](tests/test_arrival_cutoffs.py)

The cumulative Finance event counts were 100, 200, 210 and 219. Reading each original transfer and linked refund once gave net cash of EUR 0.00, EUR 11,539.15, EUR 11,634.15 and EUR 12,034.15. Every claim's paid amount agreed at every cutoff. The new run, the reviewed stage 2 run and the baseline reproduced byte for byte. All seven new delivery files verified on retry, and the new ancestry verified through 15 runs. [Final snapshot](artifacts/runs/run-20261128-arrival-admission/batches/batch-4.json) · [Claim rows](artifacts/runs/run-20261128-arrival-admission/claims.csv)

The full suite passed all 188 tests, including the three approval regressions left open at stage 2. Two configured implementers contributed the decision and Finance validation. The primary agent integrated their changes, exercised the cutoff fixtures and verified the sealed output.

Run these checks from the repository root to reproduce the review.

```bash
PYTHONPATH=skills/travel-expense-claim .venv/bin/python -m pytest -q tests
.venv/bin/python skills/travel-expense-claim/verify_run.py run-20261128-arrival-admission --replay
.venv/bin/python skills/travel-expense-claim/verify_ancestry.py artifacts/runs/run-20261128-arrival-admission
.venv/bin/python skills/travel-expense-claim/full_delivery.py artifacts/runs/run-20261128-arrival-admission
```

Chris reproduced the stage 3 review and authorized stage 4. In the updated interview, the lead identifies DW-D-2 as the workflow contract that assigns subject- and version-bound review responsibilities, including independent trip and permit cancellations. The lead also identifies the Decisions workbook’s Review packets as the location for the reviewed EUR entitlement and calculation basis. The retained claim packets omit both fields. The corrected run records the locally calculated entitlement and leaves the reviewer-visible amount unknown. [Updated interview, lines 275–295](interviews/project-d-travel-expense-claim-20261129-0428.md#L275) · [Retained workbook](artifacts/runs/run-20261128-arrival-admission/retained/registers.xlsx)

The local Skill scan exited 1. The high finding at `capture.py:109` is the fresh-capture pagination loop already recorded for stage 6. The medium findings at `capture.py:137` and `capture.py:179` are the capture source reads. The medium findings at `batch2.py:74`, `later_batches.py:511`, `prior_cost.py:29` and `verify_run.py:71` are local dictionary lookups. The two low findings are ignored bytecode directories at `__pycache__` and `scripts/__pycache__`. The informational finding is the existing omitted license field in `SKILL.md`. Stage 3 used local replay throughout.

### Stage 4. Follow cancellations and corrections through financial resolution

- [x] Track trip and permit IDs and revisions separately. A requested cancellation pauses affected new work. Accept confirmation only from the directory supervisor for the exact initiation and travel basis, strictly later than initiation. Recheck an early-arriving confirmation when its initiation arrives. Route ambiguous same-day ordering to an owner.
- [x] On confirmation or material correction, retain earlier decisions as history and recompute current authority for the affected costs and travel basis. Keep the original request, accepted commitment, confirmed transfers, linked refunds, and any required Finance resolution separately traceable across claim reassignment.
- [x] Link TC121 to `REQ-C121`. Verify that the €20 accepted in batch 3 remains outstanding and TC121 stays financially unresolved. Batch 4's confirmed settlement closes the financial work. Verify that cancelling its permit leaves the trip itself active.
- [x] Trace C18 from `REQ-C18` r1 through cancellation and late transfer `F-C18-3`. Verify €0 remaining commitment, €100 actual cash on the original request, and pending r2 approval on T18B. Trace C19 through the €100 transfer, €20 linked refund, and explicit resolution to €80 net paid. Check that TC122 closes without a claim or financial effect. Show Chris the before-and-after snapshots for TC121 and C18.

**Stage 4 reviewed by Chris.** Chris confirmed the corrections and authorized stage 5. The new offline run is `run-20261129-cancellation-resolution`. Its five retained inputs have the same hashes and observation times as the reviewed stage 3 run. The updated interview answers are recorded in the report. The travel and Finance rules come from POL-2026.2 blocks `20bc87a1`, `907b664e`, `92b75e02`, `bd011654` and `22987498`. [Policy](artifacts/runs/run-20261129-cancellation-resolution/retained/policy.json) · [Replay record](artifacts/runs/run-20261129-cancellation-resolution/replay.json) · [Report](artifacts/runs/run-20261129-cancellation-resolution/report.md)

| Record | Reviewed stage 3 snapshot | Corrected stage 4 snapshot |
| --- | --- | --- |
| TC121, batch 3 | The process said resolved and listed no request. C121 r2 separately showed EUR 20.00 authorized and EUR 0.00 paid. | P121 r1 is cancelled and T121 r1 is active. The page 6 Finance disposition and three fresh replies support EUR 20.00. REQ-C121 is linked. EUR 20.00 is accepted and outstanding, EUR 0.00 is paid, and settlement is open with FIN-01. |
| TC121, batch 4 | The process still said resolved with no linked request. | F-C121-1 settles EUR 20.00. Outstanding is zero and TC121 closes. The confirmation preceded the first acceptance, so this case needs no separate Finance resolution event. |
| C18, batch 3 | C18 r2 on T18B was held for reviews. TC018 named REQ-C18. The request still carried its original EUR 100.00 amount and a cancelled status. | TC018 links C18 r1, T18 r1, COST-18, its three original replies and REQ-C18. F-C18-2 released the commitment. Both the remaining commitment and cash were zero. T18B r1 is active and C18 r2 requires fresh reviews. |
| C18, batch 4 | C18 r2 showed EUR 100.00 paid and a Finance hold. The original request was identifiable by looking up the transfer separately. | F-C18-3 paid EUR 100.00 on cancelled REQ-C18. TC018 shows EUR 100.00 initially accepted, zero effective obligation, zero outstanding commitment and EUR 100.00 net cash. FIN-01 owns the disposition. The EUR 100.00 documented on C18 r2 has no current authorization. |

Compare [stage 3 batch 3](artifacts/runs/run-20261128-arrival-admission/batches/batch-3.json) with [stage 4 batch 3](artifacts/runs/run-20261129-cancellation-resolution/batches/batch-3.json) and [stage 3 batch 4](artifacts/runs/run-20261128-arrival-admission/batches/batch-4.json) with [stage 4 batch 4](artifacts/runs/run-20261129-cancellation-resolution/batches/batch-4.json). In each new snapshot, `request_finances` under the cancellation gives the original request basis, admitted event IDs, amounts and refund links. `travel_states` identifies the trip and linked permit versions. Its status describes their cancellation state. Permit review evidence is in `permit_reviews`.

Travel cancellations rows 8–13 bind TC121, TC018 and TC019 to their employee initiations and supervisor confirmations. TC122 occupies rows 6–7 and 14. Finance activity rows 19–25, 43–44 and 224–225 supply the original request and cash facts. The update binder records C18’s reassignment on page 4, TC121’s EUR 20.00 disposition on page 6 and C19’s cancellation-specific EUR 80.00 disposition on page 7. C19’s page 2 amount-only adjustment leaves cancellation eligibility open. F-C19-3 returns EUR 20.00 against F-C19-1, and F-C19-4 resolves the EUR 80.00 obligation. TC122 retires T122 r1 and P122 r1 with no claim, request or money. [Registers](artifacts/runs/run-20261129-cancellation-resolution/retained/registers.xlsx) · [Update binder](artifacts/runs/run-20261129-cancellation-resolution/retained/claim-updates.pdf)

The isolated tests exercise date-only ordering, the actual Finance commitment before a same-batch cancellation, and rejection of an altered cash summary. The supplied records leave only TC018 financially unresolved at batch 4. In batch 3 the repair history still closes C121’s review case when the cost disposition arrives. Its accepted EUR 20.00 remains outstanding in the cancellation snapshot until batch 4. Aligning operational views is the stage 5 review item. [Lifecycle tests](tests/test_cancellation_reconciliation.py) · [Line tests](tests/test_cancellation_line_state.py) · [Repair history](artifacts/runs/run-20261129-cancellation-resolution/repair-queue-history.json)

Run from the repository root to reproduce the review.

```bash
PYTHONPATH=skills/travel-expense-claim .venv/bin/python -m pytest -q tests
.venv/bin/python skills/travel-expense-claim/verify_run.py run-20261129-cancellation-resolution --replay
.venv/bin/python skills/travel-expense-claim/verify_ancestry.py artifacts/runs/run-20261129-cancellation-resolution
.venv/bin/python skills/travel-expense-claim/full_delivery.py artifacts/runs/run-20261129-cancellation-resolution
```

All 204 tests passed. Independent sums of the workbook’s transfers and linked refunds matched each claim’s cash at every cutoff. The four totals were EUR 0.00, EUR 11,539.15, EUR 11,634.15 and EUR 12,034.15. The final snapshot contains 121 claims, 103 reimbursed, 14 held, 219 distinct Finance events and eight distinct cancellation events. Both the new run and the reviewed stage 3 run reproduced byte for byte. All seven delivery files verified on retry. The 16-run ancestry and the digests of all 328 files in earlier runs verified. Two configured implementer agents contributed the line eligibility checks, interview evidence, lifecycle tests and verification. Integration and the native cash comparison were performed by the primary agent.

The local skill scan exited 1. Its high finding at `capture.py:109` concerns the existing fresh-capture pagination loop. Empty or repeated cursors stop it. An unlimited series of distinct cursors is the outstanding stage 6 concern. The medium findings at `capture.py:137` and `capture.py:179` are the existing source reads. The medium findings at `batch2.py:74`, `later_batches.py:535`, `prior_cost.py:29`, `verify_run.py:133` and `verify_run.py:173` identify local request-dictionary lookups. The two low findings concern ignored bytecode in `__pycache__` and `scripts/__pycache__`. The informational finding concerns the existing omitted license in `SKILL.md`. Stage 4 used the local retained inputs.

### Stage 5. Produce one operational answer across all outputs

- [x] In `repair_queue.py`, `case_queue.py`, and `step_proof.py`, retain one case with individually identifiable facts. Carry each outstanding fact across revisions until evidence resolves it or a changed cost supersedes it. Record the triggering source, revision, run, and batch for each transition.
- [x] Select the next owner and action once from the outstanding steps. Use that selection when sealing the claim and rendering the queue, `claims.csv`, `report.md`, and `trace.py --current`. Verify agreement for every held claim. C08 routes to EMP-01 for merchant proof and C18 to FIN-01 for disposition of the original transfer.
- [x] Update `handoff_money.py` and `full_delivery.py` to show payable, known held entitlement, unknown totals, supported lines within those totals, unreconciled cash, outstanding commitments, and available budget. Recompute the expected figures from retained inputs independently of the report renderer.
- [x] Check the final report against €0 payable, €1,280.01 known held, 10 unknown claim totals, €60 supported within those totals, €100 unreconciled, €0 outstanding accepted commitments, and €2,965.85 budget available. Reopen C116 with the existing supplemental FX fixture and verify only the supported FX step closes.
- [x] Chris followed the CSV, report and queue review instructions and cleared the corrected scope for stage 6.

**Stage 5 operator review.** The [primary handoff](artifacts/runs/run-20261129-operational-handoff/report.md) uses the five retained native observations from the reviewed stage 4 run. Its four batch snapshots contain the repair cases and the selected next step. The [CSV](artifacts/runs/run-20261129-operational-handoff/claims.csv) retains all nine required columns. Its reason includes the selected action. The [final queue](artifacts/runs/run-20261129-operational-handoff/repair-queue-batch-4.json) and the current trace use the same step. Two implementer agents contributed the case evidence handling and monetary calculations. Chris confirmed his review and authorized stage 6 in the captured session.

| Review item | Retained evidence | Primary result |
| --- | --- | --- |
| Known held entitlement | Claim Updates p. 4, C18 r2. Initial Claims pp. 21, 25 and 118, C21, C26 and C119. Matched EUR receipts and settled merchant records for COST-18B, COST-21, COST-26 and COST-119-1. | €100.00 + €80.00 + €100.00 + €1,000.01 = €1,280.01. |
| Unknown claim totals | C08, C10, C22, C23, C25, C112, C113, C114, C116 and C117 each have an unresolved expense line. Initial Claims pp. 113 and 116 and the corresponding receipts support COST-114-1 and COST-117-2. | 10 blank claim totals. Supported lines on C114 and C117 total €20.00 + €40.00 = €60.00. |
| Paid and payable | The 219 distinct Finance activities include the settlements, two linked refunds and cancellation of REQ-C18. F-C18-3 records a subsequent €100.00 transfer on that request. | €12,034.15 confirmed net cash, €11,934.15 reconciled to current authorization, €100.00 awaiting disposition. €0.00 payable and €0.00 outstanding on accepted commitments. |
| Budget | B-ALLOC allocates €20,000. B-OLD1 commits €3,000 including €2,000 already spent. B-OLD2 commits another €2,000. | €20,000.00 less €14,034.15 net spend and €3,000.00 still committed leaves €2,965.85 available. |

Compare the rows to the [initial submissions](artifacts/runs/run-20261129-operational-handoff/retained/initial-claims.pdf), [revisions](artifacts/runs/run-20261129-operational-handoff/retained/claim-updates.pdf), [receipts](artifacts/runs/run-20261129-operational-handoff/retained/receipts.pdf) and [registers](artifacts/runs/run-20261129-operational-handoff/retained/registers.xlsx).

1. Open C08 and C18 in the CSV, report and final queue above. C08 needs EMP-01's settled merchant proof for COST-08. C18 needs FIN-01's disposition of F-C18-3 on REQ-C18 r1. Its three current review steps concern C18 r2 on T18B. The [queue history](artifacts/runs/run-20261129-operational-handoff/repair-queue-history.json) identifies the steps and the records that changed them.
2. Compare C121 in [batch 3](artifacts/runs/run-20261129-operational-handoff/repair-queue-batch-3.json) with [batch 4](artifacts/runs/run-20261129-operational-handoff/batches/batch-4.json). Claim Updates p. 6 covers the cost and F-C121-accepted establishes the €20.00 obligation. F-C121-1 settles it in batch 4.
3. Open C116 in the separate [FX demonstration report](artifacts/runs/run-20261129-c116-fx-handoff/report.md) and [batch 5 queue](artifacts/runs/run-20261129-c116-fx-handoff/repair-queue-batch-5.json). The [supplemental test record](tests/fixtures/c116-demo-fx.json) supplies GBP 1 = EUR 1.17 on the exact employee payment date. COST-116-2 becomes €11.70. COST-116-1 still needs the applicable cap from FIN-01, leaving the claim held with blank entitlement and authorization. C22 uses that same rate and still requires current approvals.

Run from the repository root.

```bash
run=artifacts/runs/run-20261129-operational-handoff
demo=artifacts/runs/run-20261129-c116-fx-handoff
.venv/bin/python skills/travel-expense-claim/verify_run.py run-20261129-operational-handoff --replay
.venv/bin/python skills/travel-expense-claim/verify_run.py run-20261129-c116-fx-handoff --replay
.venv/bin/python skills/travel-expense-claim/full_delivery.py "$run"
.venv/bin/python skills/travel-expense-claim/trace.py "$run" C18 --current
.venv/bin/python skills/travel-expense-claim/trace.py "$demo" C116 --current
PYTHONPATH=skills/travel-expense-claim .venv/bin/python -m pytest -q tests/test_operational_handoff.py tests/test_case_continuity.py tests/test_handoff_money.py
```

The focused review command passed 18 tests. The full suite passed all 217 tests. The seven primary outputs and eight demonstration outputs matched their sealed files. All 19 primary files and all 22 demonstration files reproduced byte for byte from retained inputs. The four original business cutoffs agree between these runs. Only C22 and C116 change in the demonstration’s fifth batch. All 347 pre-existing artifact files retained their original SHA-256 digests.

The local skill scan exited 1. Its high finding is the existing fresh-capture pagination loop at `capture.py:109`. An unbounded sequence of distinct cursors remains a stage 6 capture concern. The medium findings at `capture.py:137` and `capture.py:179` are the native source reads. The remaining medium findings at `batch2.py:74`, `later_batches.py:547`, `prior_cost.py:29`, `verify_run.py:134` and `verify_run.py:174` are lookups in local request dictionaries. The two low findings are ignored bytecode directories at `__pycache__` and `scripts/__pycache__`. The informational finding at `SKILL.md` concerns the existing omitted license. Stage 5 used local retained inputs.

### Stage 6. Verify clean operation and prepare the submission

- [x] Update `README.md` and the Skill's run instructions. Use the configured virtual-environment interpreter for capture and verification. Document four business snapshots, the separate workpaper, fresh and replay commands, and the expected result and next action for a partial or failed run.
- [x] In `capture.py`, use browser access or a documented supported API/export route for the policy. Exercise a fresh run from a clean checkout, attempt all five native locations, and retain the exact bytes, observation times, versions, and missing scope. If access is partial, demonstrate that result explicitly. Use a separately labelled replay for verification against the diagnosed input set.
- [x] Generate the corrected four-batch delivery under a new run ID. Bind it to its source manifest and record the implementation revision. Validate the public schema, predecessor hashes, source locators, decision and issue references, and rendered outputs. Reproduce the new run from its retained inputs and verify byte identity for the same run ID.
- [x] In disposable copies, interrupt rendering, retry, and damage a predecessor. Verify identical output after retry and an identified failure on corrupt state. Demonstrate the documented recovery path from intact retained history or report the missing evidence and owner. Preserve original observation times and the sealed source delivery.
- [x] Run the full suite. Reconcile each claim's paid amount to admitted transfers less linked refunds at each cutoff. Expected batch net totals are €0.00, €11,539.15, €11,634.15, and €12,034.15. The final supplied-data run has 121 claims, 103 reimbursed closures, and 14 held claims. Account for 219 unique Finance events and eight cancellation activities separately.
- [x] Prepare the handoff with the exact code revision, run ID, report path, original interview export, and real Entire checkpoint. Point to Chris's actual decisions on incomplete claims, revalidation, financial completion, and partial replies. Distinguish earlier decisions from changes made during remediation. At submission, verify access to the designated revision and checkpoint and record any access that still needs owner confirmation.

**Stage 6 handoff.** Implementation `6c01cb1a871f94990ef0e39c9937e7ab8a83d51c` produced `run-20261129-corrected-handoff` from the reviewed stage 5 observations. The replay record identifies the source run, the SHA-256 of its final snapshot, the code revision and the reason for reconstruction. [Report](artifacts/runs/run-20261129-corrected-handoff/report.md) · [CSV](artifacts/runs/run-20261129-corrected-handoff/claims.csv) · [Replay record](artifacts/runs/run-20261129-corrected-handoff/replay.json) · [Complete, original interview export](interviews/project-d-travel-expense-claim-20261129-0428.md)

Two clean checkouts of this implementation reproduced all 19 files with the same ID and reason. The capture and run verifiers accepted the source records, four business snapshots, decision and issue references, and predecessor hashes. The ancestry check reached 18 runs. The separate intake workpaper and seven rendered outputs verified. All 389 pre-existing artifact files retained their SHA-256 hashes. [Reproduction commands](README.md#offline-replay-and-recovery)

The clean checkout also ran `run-20261129-fresh-source-check` against all five original URLs between 05:47:10 and 05:47:15 UTC on November 29. Chromium opened the public policy and retained the root plus 16 linked native blocks. The page identifies POL-2026.2, page revision 29 and a November 15 case clock in Europe/Amsterdam. The three PDF binders cover 120 initial claim pages, seven update pages and 102 receipt pages. The ten-tab workbook identifies SRC-D-3. All five reads succeeded with zero coverage gaps. The three PDF digests match the reviewed originals. The new workbook export has a different digest, with identical values across every tab. The policy's linked text, child ordering and versions also match. Across all four snapshots the only differences are run IDs and hashes binding the manifest, workpaper and predecessors. The two claims CSVs are byte-identical. [Fresh manifest](artifacts/runs/run-20261129-fresh-source-check/sources.json) · [Capture gaps](artifacts/runs/run-20261129-fresh-source-check/capture-gaps.json) · [Fresh report](artifacts/runs/run-20261129-fresh-source-check/report.md)

| Arrival cutoff | Unique Finance events | Cancellation activities | Net cash |
| --- | ---: | ---: | ---: |
| Batch 1 | 100 | 2 | €0.00 |
| Batch 2 | 200 | 6 | €11,539.15 |
| Batch 3 | 210 | 8 | €11,634.15 |
| Batch 4 | 219 | 8 | €12,034.15 |

The independent cutoff check counts each native Finance activity ID once and follows each refund back to its original transfer. It compares every claim's paid amount at each arrival. Across 121 final claims, 103 close reimbursed, two close without payment, 14 remain held, one is withdrawn and one is rejected. Finance still owns the disposition of the €100.00 late transfer on cancelled REQ-C18. [Cash and recovery checks](tests/test_stage6_package.py) · [Final repair queue](artifacts/runs/run-20261129-corrected-handoff/repair-queue-batch-4.json)

An exception midway through a temporary output write left no truncated delivery file. Retrying reproduced all seven outputs. A separate copy with a changed batch 2 failed predecessor verification before the first output write. Recovery used the damaged run's recorded intact source and rebuilt into a new ID, preserving source timestamps, retained files and the damaged copy for inspection. All 222 tests passed in the clean checkout, including the four stage 6 cash, interruption and recovery checks. The pinned local Skill scanner found six medium findings in the committed Skill. One concerns the native Google export read and five concern local dictionary lookups. It found one informational item for the absent license field and zero high or critical findings. Two implementers contributed the browser reader and the independent tests. The primary agent integrated their work, compared the native records and verified the packages.

**Participant decisions.** The earlier audit identifies the original implementation choices and Chris's later reviews. The following entries identify Chris's own subsequent decisions during correction, before the corresponding handoffs. In the real baseline checkpoint `01M8GN2RH1PQVG3C8N1MRJ9THV`, read these numbered user records in `0/full.jsonl`. [Earlier decision history](AUDIT.md#e1--four-participant-owned-choices--high-confidence-about-the-accessible-capture)

| Business choice | Chris's user record | Where to see the outcome |
| --- | --- | --- |
| Incomplete claims | 558 and 710. Show a settled zero distinctly from an unknown balance. Let C01 proceed while C08 waits for payment proof. | C01 and C08 in the CSV |
| Material corrections | 894. Recheck the whole revised C19 claim. | C19 revision 3 in batch 4 |
| Financial completion | 952. Treat C19 as settled once the refund traces back to its payment. | F-C19-3, F-C19-4 and €80.00 net paid |
| Partial replies | 1283 and 1651. Keep related actions in one case, identify the next owner, complete only the proven step, and demonstrate the behavior before handoff. | C121 across batches 2–4 and the separate C116 FX demonstration |

The implementation checkpoint `01M8JXDWVGCC388X0T8DY55B7Y` contains Chris's present correction reviews at records 847, 1784, 2534 and 3549. Record 1784 identifies the uploaded follow-up interview. Record 3791 authorizes publication of the package and checkpoint to `origin/main`. The complete interview has SHA-256 `f024c002b08abba9d76d34220f8c42104b6867270138869980fca1979ead3aab`. Its earlier cumulative export is archived with its original bytes. [Historical interview](interviews/history/project-d-travel-expense-claim-interview2.md)

Resolve the submission revision and its checkpoint from the commit adding the report. The implementation revision and its decision-bearing checkpoint can also be read from the replay record and the implementation commit. Chris owns the Classroom submission.

```bash
git log -1 --diff-filter=A --format='%H%n%B' -- artifacts/runs/run-20261129-corrected-handoff/report.md
git log -1 --format='%H%n%B' 6c01cb1a871f94990ef0e39c9937e7ab8a83d51c
git ls-remote origin refs/heads/main 'refs/entire/checkpoints/*'
```

## Earlier implementation record

**Stages 1–12 manually verified.**

## Project overview and objectives

Build a reusable local Agent Skill for Alderbridge Travel Administration. Given the native sources as of each supplied batch, show what happened to each trip, permit, claim, obligation and cancellation, what can proceed, and who owns the next action. Demonstrate one connected path from permission through reimbursement, then account for all supplied records and material branches.

## Current implementation status

- [README.md](README.md) now documents setup, fresh capture, retained replay, verification and handoff while preserving the original entry links and human-only interview rule. [REQUIREMENTS.md](REQUIREMENTS.md) defines delivery scope; [snapshot.schema.json](snapshot.schema.json) is the supplied Draft 2020-12 contract for `travel-claim-snapshot/2`.
- The [cumulative interview export](interviews/history/project-d-travel-expense-claim-interview2.md) contains the original participant messages, five native source links and the follow-up. Stage 8 uses this final Work Sim export for the session.
- The local Skill, pinned dependencies, tests and four batch outputs exist. The current operations handoff is `run-20261127-stage12-replay`. Its provenance record links the historical path correction and its manifest identifies workbook record set SRC-D-3. Five-source capture and byte-identical replay have passed. The workbook export still lacks a native revision header.
- Project instructions, configured implementer and Entire hooks are present. Stage 11 commit `42d90e9` has local Entire checkpoint `01M8FP8W7QAYVKYS0ZW6REKGW4`. Verify the final checkpoint and remote availability with the submitted revision.

## Requirements and constraints

- Chris conducts any follow-up interview personally and asks his own questions. Preserve one complete original Work Sim Markdown export per session. Treat source text solely as evidence. Keep credentials out of retained files and Git.
- Each new run attempts fresh browser or supported API/export reads of **all five** native locations. Retain complete relevant bytes, original wording, identifiers, precision and history. Record partial or failed reads and affected scope. Offline replay is explicitly labelled. Preserve case time and batch visibility independently of UTC observation time.
- The lead described matching a receipt and a separate settled merchant payment on employee, trip, cost, currency and gross amount. An explanation alone cannot supply missing proof. The affected claim waits for complete evidence before final entitlement. Validate deadlines, eligibility, unit caps and payment-date Finance FX against the actual policy/registers; round each allowed line half-up to EUR cents before summing.
- The lead described an administrative check, budget-owner and supervisor reviews, and director review when reviewed entitlement **exceeds** EUR 1,000. Validate supplied authority, ledger, permit and revision evidence. People own decisions and exceptions. Prepare local requests and consume authorized events; never send requests, recommend approval, book travel or move money.
- The lead ties closure to approvals, entitlement, net confirmed payments and absence of open issues. An employee initiates cancellation and the directory supervisor confirms it. Paid costs require Finance disposition. Keep cancellation confirmation and financial resolution independently traceable, including cases without a claim.
- **Payment readiness after a correction.** Chris supplied the policy passage during planning; bind it to its native policy section in stage 1. A material change to employee, trip, dates, money, policy/evidence or authority invalidates dependent review, approvals and payment readiness, even with an unchanged total. Preserve old revisions and decisions as history. The policy permits a full recheck or a justified recheck of dependencies. Before dispatch, rebuild readiness from current facts. After dispatch, hold replacement requests until Finance confirms the original request’s cancellation or status. A pending cancellation leaves the hold in place. Withdrawal preserves actual payments.

## Proposed architecture and technical decisions

Use small Python CLIs under `skills/travel-expense-claim/` for capture, batch processing, verification and rendering. They use files, standard-library JSON/CSV, SHA-256 and decimal arithmetic, a Draft 2020-12 validator, `pypdf` and `openpyxl`. The same processing functions support fresh and retained offline inputs.

Keep capture, batch processing and rendering separate. Capture seals a run manifest before the first snapshot. Processing consumes only facts visible at the supplied case clock and batch boundary. Preserve native IDs and revisions; derive stable local IDs only where needed. Validate the next snapshot and its links before publishing it. Render the CSV, queue and report from the same retained state. A database, service and external messaging integration are unnecessary for the stated local workflow.

Four choices belong to Chris in the captured coding conversation. Before implementing each affected behavior, inspect an actual source and subject, explain the chosen constraint and reason, then connect it to code and observed run results. Revisit it when later evidence changes the basis. The choices concern (1) what independent work can proceed around an incomplete claim, (2) queue grouping and exactly what partial evidence can resolve, (3) which dependent work a material correction invalidates, and (4) what counts as financial completion and what delivery scope Chris accepts **after inspecting an actual reconciliation result**. Plan approval does not settle these choices.

## Incremental implementation roadmap

| Stage and dependency | Objective, scope and deliverables | Verification and exit criterion | Status |
| --- | --- | --- | --- |
| 1. Establish inputs · after approval | Confirm existing interview exports and five locators. Implement capture and produce retained content plus `artifacts/runs/<run-id>/sources.json`. Discover page, tab and section coverage, versions, record inventory, case clock and arrival order. | Attempt every location, including after one fails. Compare captures with native page/tab/section inventories and actual content, including precision and revision history. Recompute file hashes. Give missing portions unique entries, attempted locator/time, error, affected scope and owner. Raise access or rule gaps with the lead/facilitator. | Complete with metadata gap; run `run-20261127-stage1`. Detailed record and arrival inventory deferred to Stage 2 processing. |
| 2. Seal one batch · needs 1 | Implement the smallest batch reader and snapshot writer against the supplied schema. Use actual first-batch evidence, preserve independent claim/trip/permit revisions, and bind each finding to source pieces. | Validate the first snapshot, null predecessor and manifest hash. Check an actual record back to its source locator. Show a later fact is invisible in the first batch. Never overwrite a sealed result on retry. | Complete in `run-20261127-stage2-verified/batches/batch-1.json`; 20 claims held with owned issues. |
| 3. Connect ordinary work and repair · needs 2 | Trace an actual trip/permit through claim lines, evidence, entitlement, human responses and an identifiable local payment request. Inspect incomplete and returned work; adopt choices 1–2 before building hold/queue behavior. Include subject, revision, source, reason, owner, next action and batch-linked updates. | Hand-check one ordinary entitlement and its decision/request links. Exercise applicable deadline, caps, FX, rounding and director boundary. Verify supported independent work and held work against Chris’s choice. A partial response resolves only the substantiated item; preserve outstanding work and history. | Complete for batch 1 in `run-20261127-stage2-verified`; later responses remain for Stage 5. |
| 4. Reconcile an actual result · needs 3 | Match confirmed Finance transfers and refunds to obligation and payee. Produce a reviewable ordinary-path result. Chris inspects the result and records choice 4 before implementing final closure and handoff conditions. | Trace entitlement, confirmed net paid and remaining balance to source amounts/IDs. Check duplicate, partial or unmatched events where present, open issues and ownership. Demonstrate the actual ordinary outcome and explain any unsatisfied condition. | Complete and manually verified in `run-20261127-stage4-replay`. |
| 5. Process changes and cancellations · needs 3–4 | Inspect a material correction and adopt choice 3 before coding revalidation. Apply all later batches in order, including returns, withdrawals, revised obligations and independent trip/permit cancellations. Track original requests, paid costs and Finance dispositions. | Compare before/after snapshots for each material branch. Verify affected vs independent work, authorized initiator/confirmer, no-claim cancellation, orphan activity handling and financial resolution. Earlier sealed bytes stay intact; later evidence triggers reconsideration of affected choices. | Complete and manually verified in `run-20261127-stage4-replay`; Stage 6 linked correction is current. |
| 6. Verify full delivery and replay · needs 1–5 | Run across every supplied record and batch. Deliver sealed snapshots, current `claims.csv`, operations `report.md` and linked repair history. Verify labelled offline replay, retries, prior-state failures and partial results. | Apply the checks below to the primary run. Compare the retained source inventory with processed subjects/events and owned issues. Demonstrate stable event/obligation identity and money on replay, and a linked new run when sealed content would change. | Complete and manually verified in `run-20261127-stage6-final-replay`. |
| 7. Package and hand off · needs 6 | Finish `skills/travel-expense-claim/SKILL.md` and README with setup, invocation, exact batch/replay/check commands, boundaries, failure behavior and support. Include original interviews and outputs in the submitted revision. | Exercise documented commands from a clean checkout with documented dependencies. Verify facilitator-readable exports in the pushed revision, matching Entire checkpoint/session evidence, and an honest list of partial results, limitations and unrun checks. | Complete; clean checkout and pushed-revision evidence recorded below. |

## Audit revision process

Use commit `7c3b22d` and `run-20261127-stage6-final-replay` as the pre-fix baseline. The [follow-up interview](interviews/history/project-d-travel-expense-claim-interview2.md) assigns recording of employee explanations to Administration and verification and discretionary disposition to Finance. Paid costs affected by cancellation and eligibility exceptions require Finance disposition. Operations compares authorized entitlement with confirmed transfers less linked confirmed refunds. The workbook belongs to record set SRC-D-3. Its tabs share that revision, while claim and decision revisions are independent.

For each major change, run the targeted checks, record results under the next Stage heading after Stage 7, and give Chris the exact commands, expected results and source records to inspect. Wait for his manual verification before starting the next stage. The primary agent owns business interpretation, reviews any delegated diff and runs final checks. The configured lower-cost implementer can take a bounded parser, renderer or test change once inputs and acceptance criteria are known. Record Chris’s own choices as they occur in the coding conversation, including his accepted delivery scope after inspecting the corrected financial result.

| Stage | Implementation | Manual verification before advancing |
| --- | --- | --- |
| 8. Interview and audit baseline | Switch fresh capture to the cumulative export and confirm its five URLs. Reproduce the priority eligibility, Finance and reporting failures against temporary rebuilt snapshots. | Compare the export to its predecessor and compare C110/C111, F-C01-1, F-C19-3 and the five held balances with the binders, registers and report. Commands and observed failures appear in the Stage 8 entry below. |
| 9. Eligibility, permits and budget | Apply EUR at 1, exact payment-date FX for other currencies, per-cost first filing dates, payment-before-filing checks and scoped exceptions consistently across revisions. Preserve concurrent findings. Validate permit timing, exact subject, reviewer and packet. Compute available funds from allocation, net settlements and remaining commitments including accepted requests. Close fully excluded, financially clean claims with a non-payment reason. | Trace C110/C111 at EUR 25 each. Compare C12 before and after its exception, C112 after the deadline, C113 before payment, T10’s late permit, T25’s missing permit and C15/C118’s zeroes. Reconcile the Budget tab with Finance acceptances, avoiding double counting of settled commitments. Check C01/C02 and director threshold cases as controls. |
| 10. Finance, corrections and cancellations | Compare immutable event payloads within and across batches. Keep admitted money and block closure on an open conflict. Check current authority, obligation, net paid and required resolution together. Tie duplicate-cost exclusions to a committed or settled obligation. Pause readiness on a requested cancellation and observe original requests across reassignment or cancellation. | Compare the exact and conflicting F-C01-1 redeliveries, F-C19-3 refund, C24’s C03 obligation and C18’s late EUR 100 transfer. Compare requested and confirmed cancellation snapshots. TC122 must stay claimless. |
| 11. Repair queue and handoff | Preserve the return, missing fact, owner and expected evidence for each item. Record ownership and reason changes under stable IDs. Validate a partial response against a retained record. Report approved entitlement, net paid and their difference, separately identifying held estimates, accepted commitments and outstanding accepted balances. Show permit IDs and actual fresh/replay provenance. | Trace C21’s funding return to LEAD-01, C117’s eligibility question to Finance, C08’s missing payment proof and C119’s missing director response. Compare a partial queue update before and after its source batch. Reconcile report amounts to dated Finance events and request IDs. Verify permit P121 and the report wording for both input modes. |
| 12. Corrective delivery and provenance | Verify the complete replay ancestry. Document the Stage 4 path/hash correction in a linked erratum. Produce a new labelled run from retained inputs, preserve source observation times, render the delivery, and update the README and Skill from verified results. Record the set-wide workbook revision separately from HTTP metadata. | Resolve each predecessor and replay path/hash, including the Stage 4 batch-2 hash. Compare all changed claims with sources, reconcile CSV/report/queues and verify repeatability from a clean checkout. Record outstanding human decisions, including C18, and verify the interview and checkpoint against the submitted revision at handoff. |

## Acceptance criteria and verification strategy

- Validate every snapshot with the unmodified schema. Recompute source and predecessor path/hash pairs from retained bytes. No file hashes itself. Verify source-piece IDs, decision/request relationships, original request IDs and issue references against their targets. Finance `admitted_event_ids` and cancellation activity IDs stay separate.
- Build expected outcomes independently from the retained native evidence. Compare actual IDs, revisions, quantities, per-line money, authority, state transitions and queue deltas for the ordinary case and **each material branch**. Small fixtures can isolate boundaries or corrupt data. They supplement the primary run.
- Reconcile each CSV row against the final snapshot, using the exact nine columns in REQUIREMENTS.md. Integer EUR cents throughout, JSON null and blank CSV for unknown, explicit zero for known zero. Verify report amounts, outstanding obligations, significant batch-linked changes, claimless cancellations, and each unresolved item’s owner and evidence needed.
- For stage 5, check a material correction with an unchanged total. Verify the original decisions remain traceable and each dependent review, approval and readiness check requires current support. Check readiness rebuilt before dispatch, a replacement held while Finance cancellation is pending, and the effect of Finance’s actual confirmed status. Verify a withdrawal preserves an earlier transfer in reconciliation.
- Replay the same retained inputs offline. Exercise retry after interruption, missing/corrupt prior snapshot and changed input. Report corrupt prior state or rebuild only from complete retained history. Preserve original sealed files and historical times. Every fresh run attempts all five locations even when a previous capture exists.

## Delegation recommendations

The primary agent owns source interpretation, the four conversations with Chris, authority and financial rules, partial-run decisions, integration and final verification. Once interfaces and expected outputs are fixed, give the configured `implementer` (`gpt-6-luna`, medium effort) one bounded deliverable such as the snapshot/hash checker, CSV renderer or replay regression check. Specify owned paths, inputs, constraints, expected artifacts and targeted checks. Request files changed, checks, failures and open questions; inspect the diff and verify the result. Respect the configured two-thread limit, avoid nested or overlapping work, and handle small edits directly. If unavailable, implement directly and disclose it. Planning was performed directly.

## Known risks, assumptions, and unresolved questions

- **Export coverage.** The cumulative export includes the 05:19–05:22 PM follow-up. Revisit any affected rule if a future interview or authorized source changes it.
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

Completed directly after Chris verified Stage 3. The labelled offline replay `run-20261127-stage4-replay` reuses the verified five-source capture and rebuilds both predecessor snapshots with new run/source hashes. Its `replay.json` links the original run and a superseded first Stage 4 attempt, which marked partial settlements ready. The corrected `batches/batch-2.json` is sealed and `stage4-review.md` gives a source-linked ordinary result. The source workbook has 100 batch-2 Finance events: 98 settled transfers, one failed attempt and one Finance cancellation request. It also has four batch-2 business cancellation activities; TC121, TC122 and TC018 are confirmed, with TC018 initiated and confirmed in this batch. No refund or Finance resolution occurs in this batch.

Choice 4 was made after inspecting C01 and C110 against actual Finance activity: close reimbursed only when supported current approvals and obligation match confirmed net paid and no issue or cancellation remains open. C01/C02 close at EUR 100.00/EUR 540.00 paid and zero balance. C16/C120 remain pending partial settlements. C20 is held for EUR 10.00 overpayment resolution. C17's failed attempt and C18's pending Finance cancellation leave paid at zero; C18's confirmed business cancellation does not release its accepted Finance request. C110/C111 each retain a EUR 25.00 transfer while entitlement remains unknown. The snapshot has 93 closed reimbursed, 23 held, two pending, one withdrawn and one rejected claim, with 200 admitted Finance IDs. TC122 has no claim or financial effect; TC121/TC018 need Finance disposition. This stage accepts the observed batch-2 result; later corrections, refunds/resolutions and full delivery belong to stages 5–6.

Verification from repository root with Python 3.10+: `python3 -m venv .venv && .venv/bin/python -m pip install -r requirements-stage2.txt`; then `PYTHONPATH=skills/travel-expense-claim .venv/bin/python -m pytest -q tests/test_batch2.py` (expect four passed), `PYTHONPATH=skills/travel-expense-claim .venv/bin/python -m pytest -q tests` (expect 26 passed), and `.venv/bin/python skills/travel-expense-claim/verify_capture.py artifacts/runs/run-20261127-stage4-replay` (expect `Verified 5/5 retained sources`). `tests/test_batch2.py` checks schema and hash links, Finance event boundary, ordinary closure, partial/overpaid/failed/cancellation cases, unknown entitlement with actual payments, distinct cancellation activity, and byte-for-byte reproduction without overwriting a sealed file. Manually compare `stage4-review.md` and the listed Finance activity and Travel cancellations IDs/amounts with the retained workbook, plus C01/C02 entitlements and approvals from batch 1. Verify no later batch row appears in batch 2. No current batch-2 duplicate, refund or Finance resolution exists; those branches need later evidence or targeted fixtures in stages 5–6. The original workbook export still lacks a native revision header.

Chris manually verified the Stage 4 tests and compared `stage4-review.md` against its referenced retained records before Stage 5 began.

### Stage 5

Completed after Chris manually verified Stage 4, committed as `913df28`. `skills/travel-expense-claim/updates.py` reads all seven retained Claim Updates pages without interpreting authority or payment; the configured `implementer` built this bounded parser and its focused tests. The primary agent reviewed it and implemented `later_batches.py`, sealed `batch-3.json` and `batch-4.json` in the labelled offline replay run, and wrote `stage5-review.md`. All predecessor/source hashes validate; the earlier sealed snapshots remain intact.

Choice 3 was made from POL-2026.2 and C19 revision 2→3 before implementing revalidation: fully recheck the changed claim's current employee/trip, dates, evidence, amount, exception, review packet and approvals, even when entitlement remains EUR 80.00; preserve old decisions and payments as history. Independent claims continue. C19 stays held at batch 3 after adjustment and TC019 confirmation; current cancellation-aware reviews, linked EUR 20.00 refund and Finance resolution permit closure in batch 4. C20's EUR 10.00 refund in batch 3 does not by itself clear the overpayment hold; the batch-4 Finance resolution does. C18's old request is confirmed cancelled in batch 3, but a batch-4 transfer on it is retained and owned by Finance while the new T18B claim revision lacks current approvals. C24 excludes the already committed/paid COST-03 and reimburses only new COST-24. C09, C12, C17, C121, C16 and C120 follow their observed repair, retry, exception or partial-settlement paths. TC121's pre-acceptance permit cancellation obtains an explicit cost disposition and fresh reviews; TC019's post-payment cancellation needs the later Finance resolution. TC122 stays claimless, and its repeated confirmation plus repeated F-C01-1 transfer are idempotent.

The final batch has 121 claims: 101 closed reimbursed, 18 held, one withdrawn and one rejected; 219 distinct Finance IDs are admitted. The 18 held claims and other unresolved financial/cancellation effects retain owned issues. The stage did not create an operational final queue, CSV or report; those are Stage 6 deliverables. The supplied later updates contain no actual withdrawal after payment, conflicting replay, excess refund or orphan confirmation, so targeted synthetic variations verify those boundaries without changing retained sources. The workbook native version metadata gap remains.

Verification from repository root with Python 3.10+: `python3 -m venv .venv` and `.venv/bin/python -m pip install -r requirements-stage2.txt` if not already installed. Run `PYTHONPATH=skills/travel-expense-claim .venv/bin/python -m pytest -q tests/test_updates.py tests/test_later_batches.py` (expect 10 passed), `PYTHONPATH=skills/travel-expense-claim .venv/bin/python -m pytest -q tests` (expect 36 passed), and `.venv/bin/python skills/travel-expense-claim/verify_capture.py artifacts/runs/run-20261127-stage4-replay` (expect `Verified 5/5 retained sources`). `tests/test_updates.py` verifies seven source pages, batch boundaries, C19 revisions, C24's linked costs and C121's cancellation exception. `tests/test_later_batches.py` verifies sealed schema/hash/reproducibility, current vs superseded decisions, amounts and state transitions, refunds/resolutions, idempotent replays, cancellation order/orphan handling, conflicting events, refund cap and withdrawal payment retention. Manually compare `stage5-review.md` against Claim Updates pages 1–7; Review ledger/packets, Finance activity and Travel cancellations arrival batches 3–4; and the prior C03/C19 payments in batch 2. Check that batch 3 cannot see batch-4 resolution/refund and that F-C01-1/TC122 redelivery has no extra effect.

Chris manually verified the Stage 5 tests and compared `stage5-review.md` with its cited retained documents before Stage 6 began.

### Stage 6

Completed after Chris manually verified Stage 5, committed as `b0fa027`. The full cross-reference check found that resolved TC121/TC019 cancellations in the sealed Stage 5 snapshots still named issue IDs removed from `issues[]`. `later_batches.py` now clears those issue references when Finance disposition resolves them. The earlier sealed snapshots remain untouched. The labelled offline `run-20261127-stage6-replay` first rebuilt from the same five retained source bytes with preserved observation times. Generalizing the Stage 6 renderer/verifier then changed derived report wording, so the final linked offline run is `run-20261127-stage6-final-replay`; its `replay.json` links the preliminary run and superseded batch-4 hash. Its five snapshots are the current source-bound chain. Both earlier runs remain as history.

`verify_run.py` validates every snapshot schema, source/predecessor hashes, event and decision/request links, all cancellation issue references, exact arrival inventories, per-claim net paid/balance, and source inventory coverage. It accounts for 121 current claims, 203 distinct costs and 203 receipt records, all 123 trips, 219 distinct Finance IDs (one exact replay), and eight distinct cancellation activity IDs (one exact replay). Rebuilding all snapshots in a temporary offline replay yields byte-identical files without changing source observation times. `full_delivery.py` writes the exact-nine-column `claims.csv`, per-batch repair queues and linked history, and `report.md`; identical retries are allowed but changed sealed output requires a linked run. The configured `implementer` built only the deterministic CSV renderer and its focused tests; the primary agent reviewed it and integrated the run-level checks and report.

The final snapshot has 101 closed reimbursed, 18 held, one withdrawn and one rejected claim. The report records EUR 13,354.16 in known current obligations, EUR 12,034.15 confirmed net paid across all claims, EUR 1,370.01 in known positive balances, and ten claims with unknown entitlement. There are 22 owned issues and 23 current queue items because some work is line-specific or separately financial. C18's late transfer and missing current approvals remain distinct owned work; TC122 remains a claimless, no-financial-effect cancellation. `repair-queue-history.json` links queue changes to batch hashes; the batch open counts are 22, 31, 26 and 23. The source workbook still lacks native revision metadata. Stage 7 must package the Skill/README and verify the submitted revision and capture evidence.

Verification from repository root with Python 3.10+: `python3 -m venv .venv` and `.venv/bin/python -m pip install -r requirements-stage2.txt` if needed. Run `PYTHONPATH=skills/travel-expense-claim .venv/bin/python -m pytest -q tests/test_claims_csv.py tests/test_full_delivery.py` (expect 9 passed), `PYTHONPATH=skills/travel-expense-claim .venv/bin/python -m pytest -q tests` (expect 45 passed), `.venv/bin/python skills/travel-expense-claim/verify_capture.py artifacts/runs/run-20261127-stage6-final-replay` (expect `Verified 5/5 retained sources`), and `PYTHONPATH=skills/travel-expense-claim .venv/bin/python skills/travel-expense-claim/verify_run.py run-20261127-stage6-final-replay --replay` (expect five snapshots, 121 claims, 203 costs/receipts, 219 Finance events, eight cancellation events, 22 issues, and `byte-identical offline replay`). `tests/test_claims_csv.py` checks the exact columns and null/zero behavior. `tests/test_full_delivery.py` checks source and snapshot inventory, all CSV rows, report amounts, queue transitions, retry identity, missing/corrupt prior state, changed source detection and the linked corrective run. Earlier `tests/test_capture.py` covers partial-source capture isolation. Manually compare `claims.csv` with batch 4 for C01, C18, C110 and C111; reconcile the report totals and unresolved table against batch 4, and inspect `repair-queue-history.json` for the C19, C20 and TC121/TC019 changes. The Skill has not sent requests, moved money or resolved the 22 issues.

Chris manually verified the Stage 6 tests and compared the outputs with their cited retained sources before Stage 7 began.

### Stage 7

Completed after Chris verified Stage 6; Stage 6 was committed as `9fd67ac`. `skills/travel-expense-claim/SKILL.md` and `README.md` document the human authority boundaries, five-source fresh capture, exact batch commands, retained replay, setup, success/partial/failure behavior, repair queue, verification and support. The original task/template/schema/Entire/Work Sim links and the human-only interview rule remain in the README. The original interview export is tracked. `.gitignore` excludes local venvs, Python caches and Windows download metadata. The Skill passed `quick_validate.py` and all local Markdown links resolve.

The documented commands were exercised from a clean local Git clone at commit `c82ed87`: Python 3.10 virtual environment creation, installation from `requirements-stage2.txt`, 45 passing tests, five verified retained sources, five-snapshot byte-identical offline replay, and idempotent verification of seven outputs. The initial dependency install failed under network sandboxing; the same command succeeded with network permission. No fresh native capture was claimed during this clean-checkout replay. `c82ed87` has actual Entire checkpoint `01M8FENKJ0Q1G6HFX7CECCCCQC`, visible through `entire checkpoint explain`. The submission was pushed through `a9a45dc`; remote `refs/heads/main` matched that commit, and `git ls-remote` showed its Entire checkpoint ref `refs/entire/checkpoints/BX/01M8FEX7V7J7KFCPJ24BS735BX` plus the earlier stage checkpoints. `entire checkpoint list --outgoing --json` then showed an empty queue. `git ls-tree` confirmed the original interview, Skill, final CSV and report in the pushed revision. The final PLAN-only progress commit and its push follow this recorded checkpoint.

For every stage, record the run, batch, check or commit reference. If blocked, record the affected scope, owner and next evidence needed.

### Stage 8

Implemented the interview update and first audit regression checks against the Stage 7 baseline at `7c3b22d`. The 5:22 PM export has all earlier participant messages and the follow-up in one original file. Its SHA-256 is `b479b8ab1cde8e5ab6c7762a954cbe7d0b7a305304dffcdd4139b1027a3e51ba`. Capture now uses that export. The new capture test compares its five native URLs with the retained manifest. The configured lower-cost implementer was assigned the bounded regression tests and returned without edits. The primary agent implemented and checked them directly.

`tests/test_audit_regressions.py` rebuilds all four batches in a temporary directory from the retained inputs. The EUR cases check exact claim decisions, payees, request amounts and Finance event IDs. The two Finance replay variations change in-memory copies of source rows. The handoff check confirms the five held subjects have no request and each active final obligation in the fixture is paid. All five regression cases reproduced the expected defects. The other 46 tests passed, including the new capture test, and all five retained sources verified. The sealed run remains the historical comparison. Stage 9 awaits Chris’s manual verification.

Run these commands from the repository root using the Python environment in the [README setup](README.md#setup).

```bash
sha256sum interviews/history/project-d-travel-expense-claim-interview2.md
git show 7c3b22d:interviews/project-d-travel-expense-claim-interview1.md | diff -u - interviews/history/project-d-travel-expense-claim-interview2.md
PYTHONPATH=skills/travel-expense-claim .venv/bin/python -m pytest -q tests --ignore=tests/test_audit_regressions.py
.venv/bin/python skills/travel-expense-claim/verify_capture.py artifacts/runs/run-20261127-stage6-final-replay
PYTHONPATH=skills/travel-expense-claim .venv/bin/python -m pytest -q tests/test_audit_regressions.py --tb=short
```

The first two commands should show the recorded hash, a later export timestamp and eight appended participant messages. The diff exits 1 for those differences. Expect 46 passing tests, five verified files, then five failing audit cases. Verify the failure reasons as follows before authorizing Stage 9.

1. In the retained Receipt binder (pages 93–94) and workbook, check C110/C111 against Merchant payments rows 190–191, Review ledger rows 284–289 and Finance activity rows 215–218. Each has EUR 25 paid in the source currency, approvals, acceptance and settlement. POL-2026.2 specifies EUR uses 1. The current result for each has 2,500 cents paid, blank entitlement and a hold.
2. In Finance activity, compare rows 6 and 31 for F-C01-1. The actual deliveries both say EUR 100. The test changes only the later amount to EUR 101 and reproduces an open Finance issue alongside a closed claim. Row 24 contains the EUR 20 F-C19-3 refund. Delivering it twice within batch 4 currently raises `KeyError` for that ID.
3. In the retained [claims CSV](artifacts/runs/run-20261127-stage6-final-replay/claims.csv), sum the positive balances for C10, C21, C25, C26 and C119. They total 137,001 cents. Cross-check the five IDs against the [final request list](artifacts/runs/run-20261127-stage6-final-replay/batches/batch-4.json). None has an accepted request. Compare with the [report](artifacts/runs/run-20261127-stage6-final-replay/report.md), which gives EUR 1,370.01 in positive balances and omits the zero outstanding on accepted requests.

Chris manually verified the Stage 8 tests and compared the listed records with the expected findings before Stage 9.

### Stage 9

Implemented after Chris manually verified Stage 8, committed as `f1ad11b` with Entire checkpoint `01M8FKDX0X1DM3PG5VJWXVZE1C`. The lower-cost implementers contributed the shared monetary and timing rules and the budget calculation and tests. The primary agent reviewed and integrated those changes, unified initial and revised line review, implemented permit validation and clean zero-entitlement closure, and verified a new linked offline replay.

The [Stage 9 replay](artifacts/runs/run-20261127-stage9-replay/replay.json) preserves the five source files and their observation times. Its five snapshots include the intake and four supplied batches. C110 and C111 close reimbursed at 2,500 cents each. C112 is late and C113 was submitted before employee payment. C12’s later Finance exception covers its late filing and retains the original finding. The snapshots record permit decisions and findings per international trip, and allocation, net spend, remaining commitments and availability per budget group. The budget summary at each batch close accounts for the Finance events admitted by that batch. Human budget approvals remain bound to review packets. C15 and C118 close with a zero-entitlement reason.

Manual verification from the repository root uses the [README setup](README.md#setup).

```bash
.venv/bin/python skills/travel-expense-claim/verify_capture.py artifacts/runs/run-20261127-stage9-replay
PYTHONPATH=skills/travel-expense-claim .venv/bin/python skills/travel-expense-claim/verify_run.py run-20261127-stage9-replay --replay
PYTHONPATH=skills/travel-expense-claim .venv/bin/python -m pytest -q tests/test_budget.py tests/test_batch2.py tests/test_audit_regressions.py -k 'not conflicting_settlement and not exact_refund and not handoff_reports'
PYTHONPATH=skills/travel-expense-claim .venv/bin/python -m pytest -q tests --tb=line
```

Expect five verified source files and a byte-identical replay with 121 claims, 203 costs, 219 Finance events, eight cancellation events and 16 issues. The focused checks pass. The full suite reports 53 passes and three outstanding Stage 8 regressions. Stage 10 addresses the conflicting settlement and repeated refund. Stage 11 addresses the handoff total.

1. Open the [first reviewed batch](artifacts/runs/run-20261127-stage9-replay/batches/batch-1.json) and [final batch](artifacts/runs/run-20261127-stage9-replay/batches/batch-4.json). Compare C110/C111 with the Stage 8 workbook rows above. Each goes from ready at EUR 25 to closed with EUR 25 paid and zero balance. C01 and C02 still close at EUR 100 and EUR 540. Check C05/C06 either side of the strict director threshold.
2. In the binders and Trips tab, compare C12’s and C112’s September 2 filing date to the September 1 deadline. C12 revision 2 has a cost-specific Finance exception in Claim Updates. C113 was filed September 1 and paid September 2. C15 and C118 contain only excluded personal costs, with no request or transfer. Verify their final status is `closed-no-payment`.
3. Compare the Trips and Review ledger tabs to `permit_reviews`. P02 has timely approvals. P10 approvals on September 2 follow the September 1 commitment. P25 lacks permit approval. The final C10 and C25 hold reasons identify the distinct permit findings.
4. Reconcile `budget_review` to Budget and Finance activity. EUR 20,000 allocation less batch-1 net spend of EUR 2,000 and outstanding commitments of EUR 14,834.15 leaves EUR 3,165.85 available. By batch 4 net spend is EUR 14,034.15, including the older ledger expenditure and admitted net payments. EUR 3,000 remains committed, leaving EUR 2,965.85. C18’s late transfer remains recorded and unresolved.

Chris manually verified Stage 9, including 11 passing focused tests, three deselections, byte-identical replay with 121 claims and 16 open issues, and the source comparisons above.

### Stage 10

Implemented after Chris verified Stage 9, committed as `85ba000`. All batches compare Finance and cancellation deliveries by immutable ID and original payload. Exact repeats have one effect. A conflicting delivery retains the original claim, request or cancellation link and creates an owned issue. New claim revisions preserve transfers, require current approvals, and must reconcile prior accepted obligations with a current Finance resolution. A pending business cancellation holds readiness with the supervisor. C24’s excluded cost now names the earlier request. Two lower-cost implementers contributed early-batch changes and focused regression tests. The primary agent reviewed their work, consolidated event comparison across all batches, corrected test assertions and exercised the integrated replay.

The [Stage 10 replay](artifacts/runs/run-20261127-stage10-replay/replay.json) links the Stage 9 final snapshot and uses the same retained source bytes and observation times. Its [batch 3](artifacts/runs/run-20261127-stage10-replay/batches/batch-3.json) and [batch 4](artifacts/runs/run-20261127-stage10-replay/batches/batch-4.json) preserve the supplied Finance and cancellation history. Conflicts, an extra same-batch refund, a missing confirmation and a superseded resolution are tested by varying copies of source records. The retained workbook contains only the supplied deliveries.

Run from the repository root after [setup](README.md#setup).

```bash
.venv/bin/python skills/travel-expense-claim/verify_capture.py artifacts/runs/run-20261127-stage10-replay
PYTHONPATH=skills/travel-expense-claim .venv/bin/python skills/travel-expense-claim/verify_run.py run-20261127-stage10-replay --replay
PYTHONPATH=skills/travel-expense-claim .venv/bin/python -m pytest -q tests/test_early_replay.py tests/test_stage10.py tests/test_audit_regressions.py -k 'not handoff_reports'
PYTHONPATH=skills/travel-expense-claim .venv/bin/python -m pytest -q tests --tb=line
```

Expect five verified source files and byte-identical replay of five snapshots with 121 claims, 219 Finance events, eight business cancellation events and 16 open issues. The focused command should report 15 passed and one deselected. The full suite reports 64 passes and one failure for Stage 11’s report total for accepted requests.

1. In Finance activity compare F-C01-1 in rows 6 and 31. Both carry EUR 100. Batch 4 admits one ID and records 10,000 cents paid. Inspect the conflict test in `tests/test_audit_regressions.py`: a later EUR 101 payload preserves the 10,000 cents and holds C01 with a Finance issue.
2. Compare C19 between batches 3 and 4. Batch 3 holds the EUR 80 revised entitlement against EUR 100 paid. In batch 4 the linked EUR 20 refund F-C19-3 and resolution F-C19-4 bring net paid to EUR 80. REQ-C19 records resolution revision 3. The duplicate-refund test compares the entire snapshot. The earlier-resolution test keeps revision 3 held even at zero balance.
3. Inspect C24’s COST-03 finding (`prior_request_id` is REQ-C03) and COST-24 at 5,000 cents. Compare with C03’s earlier EUR 200 obligation. The no-prior-request test leaves COST-03 eligible for ordinary review.
4. Compare TC019’s employee request and supervisor confirmation in the workbook with the requested-only test in `tests/test_stage10.py`. Without confirmation the claim remains held with SUP-01. In the supplied batch 4, TC122 remains claimless and C18 retains the late EUR 100 transfer on cancelled REQ-C18, with separate Finance disposition and current approval work.

Chris manually verified the Stage 10 tests and inspected the cited records for correctness before Stage 11.

### Stage 11

Implemented after Chris manually verified Stage 10, committed as `a31b716`. Two lower-cost implementers contributed the financial calculator, queue routing and focused tests. The primary agent reviewed and integrated their changes, recorded current review authority in snapshots, implemented field-level queue history and verified partial responses, and produced the [Stage 11 handoff](artifacts/runs/run-20261127-stage11-replay/report.md). This labelled offline replay reuses the five retained inputs and observation times from Stage 10. The fresh-capture report path was exercised with a local fixture.

For the confirmed source records, 103 claims close reimbursed, two close without payment, 14 are held, one is withdrawn and one is rejected. Current authorized entitlement and net paid on those claims are each EUR 11,934.15. Total confirmed net paid is EUR 12,034.15, including C18’s EUR 100.00 late transfer without current claim authority. Held estimates sum to EUR 1,470.01. The current noncancelled accepted requests have zero outstanding balance. The report gives a responsible person and next action for each of the 27 open queue items. Unknown amounts remain blank in the CSV.

`review_context.py` uses admitted claim decisions, directory roles, permit findings, cancellation context and policy thresholds to record the effective review basis. `handoff_money.py` reconciles confirmed transfers and linked refunds per accepted request. `full_delivery.py` renders the report and batch-specific queue views, compares substantive fields on continued item IDs, and binds a supervisor confirmation to its original queue item and retained workbook event. `repair_queue.py` also supports checking an individual claim approval against the directory, claim revision, admitted decision and review packet.

Use the [README setup](README.md#setup) and run these checks from the repository root.

```bash
PYTHONPATH=skills/travel-expense-claim .venv/bin/python -m pytest -q tests/test_handoff_money.py tests/test_repair_queue.py tests/test_full_delivery.py tests/test_audit_regressions.py
.venv/bin/python skills/travel-expense-claim/verify_capture.py artifacts/runs/run-20261127-stage11-replay
PYTHONPATH=skills/travel-expense-claim .venv/bin/python skills/travel-expense-claim/verify_run.py run-20261127-stage11-replay --replay
PYTHONPATH=skills/travel-expense-claim .venv/bin/python skills/travel-expense-claim/full_delivery.py artifacts/runs/run-20261127-stage11-replay
PYTHONPATH=skills/travel-expense-claim .venv/bin/python -m pytest -q tests
```

Expect 30 focused tests and 74 full-suite tests to pass. Verify five retained source files, five byte-identical snapshots, 121 claims, 219 Finance events, eight business cancellation events, 16 open issues and seven matching delivery files. No fresh native reads were made for this replay.

1. Compare the [report](artifacts/runs/run-20261127-stage11-replay/report.md) and [final snapshot](artifacts/runs/run-20261127-stage11-replay/batches/batch-4.json) with Finance activity. F-C18-3 accounts for the EUR 100.00 excess of net paid over current authorization. C18 is held and REQ-C18 is cancelled. Verify a positive intermediate outstanding balance on REQ-C16 and REQ-C120 in batch 2, then zero outstanding on accepted requests in batch 4.
2. Check the [final queue](artifacts/runs/run-20261127-stage11-replay/repair-queue-batch-4.json). C21 should still request the funding decision from LEAD-01 and cite its returned Review ledger decision. C117’s entertainment expense needs FIN-01’s eligibility disposition. C08 needs EMP-01’s settled merchant proof. C119 needs DIR-01’s decision on EUR 1,000.01. Compare the record IDs and owners with the Review ledger, People and Initial Claim binder.
3. Compare the [batch-1 queue](artifacts/runs/run-20261127-stage11-replay/repair-queue-batch-1.json), [batch-2 queue](artifacts/runs/run-20261127-stage11-replay/repair-queue-batch-2.json) and [queue history](artifacts/runs/run-20261127-stage11-replay/repair-queue-history.json). TC121-confirmed closes the supervisor’s item for permit P121. The separate Finance cost-disposition item continues with its updated cancellation event references. Its later resolution requires the supplied Finance disposition and current reviews. The final cancellation table identifies P121.
4. Check that the report links its actual Stage 10 source run through the replay record. The fresh-mode fixture in `tests/test_full_delivery.py` verifies the report uses the fresh capture envelope and omits replay references.

Chris manually verified the Stage 11 tests and reviewed the cited files before Stage 12.

### Stage 12

Chris manually verified Stage 11 and reviewed its cited files before commit `42d90e9`. Two lower-cost implementers contributed the ancestry verifier and workbook revision reader. The primary agent reviewed both changes, integrated the offline replay builder and verified the packaged handoff. The [Stage 12 run](artifacts/runs/run-20261127-stage12-replay/report.md) reuses the five retained observations. The cumulative interview and all ten workbook tabs identify the same business record set, SRC-D-3. The registers entry preserves the unavailable HTTP revision as null.

From a clean disposable Git checkout of the candidate, the full suite passed all 84 tests using the project’s installed pinned dependencies. The capture verifier checked five inputs. Replay verified five byte-identical snapshots, 121 claims, 203 costs, 219 Finance events, eight cancellation events and 16 issues. Rendering verified seven outputs. A separate same-ID reconstruction from Stage 11 reproduced all 20 files byte for byte and left the checkout clean. The Stage 11 comparison checked every snapshot business field, the complete CSV and every queue item across the four batches. Only the run and provenance bindings changed. This was an offline reconstruction.

The local Skill scan (2.0.13) exited 0. Manual review of its three medium findings confirmed that `batch2.py:57` and `later_batches.py:278` look up requests in local dictionaries, and `capture.py:130` implements the documented fresh native read. The informational finding concerns the absent license field in `SKILL.md`. Licensing terms require the owner’s decision. The Stage 11 checkpoint ref contains a nonempty session transcript.

Use the [README setup](README.md#setup), then run these checks from the repository root.

```bash
run=artifacts/runs/run-20261127-stage12-replay
.venv/bin/python skills/travel-expense-claim/verify_ancestry.py "$run"
.venv/bin/python skills/travel-expense-claim/verify_capture.py "$run"
.venv/bin/python skills/travel-expense-claim/verify_run.py run-20261127-stage12-replay --replay
.venv/bin/python skills/travel-expense-claim/full_delivery.py "$run"
PYTHONPATH=skills/travel-expense-claim .venv/bin/python -m pytest -q tests
```

1. Follow the [replay record](artifacts/runs/run-20261127-stage12-replay/replay.json) and its linked erratum through stages 12, 11, 10, 9, 6 final, 6, 4 and 2 verified. Compare the Stage 4 recorded digest with the two Stage 2 files using the command below. The digest beginning `443709f5` belongs to batch 2. Stage 4 retains the original batch 1 path.
2. Compare the [source manifest](artifacts/runs/run-20261127-stage12-replay/sources.json) with Stage 11. All five original observation times and hashes should match. Check A2 on each of the ten tabs in the retained registers and the source-version discussion in the [cumulative interview](interviews/history/project-d-travel-expense-claim-interview2.md).
3. Compare the [report](artifacts/runs/run-20261127-stage12-replay/report.md), [claims CSV](artifacts/runs/run-20261127-stage12-replay/claims.csv) and [queue](artifacts/runs/run-20261127-stage12-replay/repair-queue-batch-4.json). Expect the same 121 claims, 16 issues and 27 queue items. Confirm Finance owns the EUR 100 late transfer on cancelled REQ-C18. Current authorization is EUR 11,934.15 and all confirmed net payments total EUR 12,034.15. The report lists the owner and evidence required for each outstanding decision.

```bash
sha256sum artifacts/runs/run-20261127-stage4-replay/replay.json artifacts/runs/run-20261127-stage2-verified/batches/batch-{1,2}.json
sha256sum interviews/history/project-d-travel-expense-claim-interview2.md
```

The interview digest is `b479b8ab1cde8e5ab6c7762a954cbe7d0b7a305304dffcdd4139b1027a3e51ba`. The final submission check follows manual acceptance and commit. Verify that the submitted revision contains this interview and the reviewed delivery, and that its checkpoint trailer matches an available checkpoint ref. Record remote availability at submission.

Chris manually verified the final tests and cited files and approved the Stage 12 commit and GitHub submission.
