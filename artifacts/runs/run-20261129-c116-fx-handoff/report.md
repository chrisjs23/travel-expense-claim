# Isolated FX demonstration

This run uses an example rate to demonstrate how a claim changes when FX evidence arrives.

Run `run-20261129-c116-fx-handoff`. Offline replay of `run-20261129-operational-handoff`. [Replay record](replay.json). Workbook record set `SRC-D-3`. HTTP revision header: unavailable. [Source manifest](sources.json).

## Reconciliation

Batch `batch-5` includes 121 claims. 2 closed-no-payment, 103 closed-reimbursed, 14 held, 1 rejected, 1 withdrawn.

| Measure | EUR |
| --- | ---: |
| Payable authorized balances | 0.00 |
| Known held entitlement | 1,332.66 |
| Supported lines within unknown claim totals | 71.70 |
| Total confirmed net cash | 12,034.15 |
| Cash reconciled to current authorization | 11,934.15 |
| Unreconciled confirmed cash | 100.00 |
| Outstanding accepted commitments | 0.00 |
| Available budget | 2,965.85 |

9 claims have unknown totals. The [latest snapshot](batches/batch-5.json) shows the expense lines and evidence. The [claims CSV](claims.csv) shows the claim totals.

## Local payment proposals

104 proposals prepared across all batches. 0 awaiting Finance acceptance. [Proposal history and accepted requests](batches/batch-5.json).

## Batch-linked changes

| Batch | Open cases | Outstanding steps |
| --- | ---: | ---: |
| [batch-1](repair-queue-batch-1.json) | 17 | 21 |
| [batch-2](repair-queue-batch-2.json) | 19 | 24 |
| [batch-3](repair-queue-batch-3.json) | 17 | 25 |
| [batch-4](repair-queue-batch-4.json) | 14 | 21 |
| [batch-5](repair-queue-batch-5.json) | 14 | 22 |

[Case transitions and supporting records](repair-queue-history.json).

| Batch | Repair case | Triggering records | Result |
| --- | --- | --- | --- |
| batch-2 | TC122 | registers TC122-confirmed | 1 completed. Repair case closed |
| batch-2 | C121 / TC121 | registers TC121-confirmed | 1 completed. FIN-01 next. Provide Finance disposition for COST-121 under TC121 |
| batch-2 | C17 | initial-claims page-17, F-C17-1 | 1 opened. FIN-01 next. Authorize a retry or provide a Finance disposition |
| batch-2 | C18 | TC018-requested, TC018-confirmed, initial-claims page-18, F-C18-1 | 2 opened. FIN-01 next. Provide Finance disposition for COST-18 under TC018 |
| batch-2 | C20 | initial-claims page-20, REQ-C20 | 2 opened. FIN-01 next. Verify a refund linked to the excess payment on REQ-C20 |
| batch-3 | C09 | claim-updates page-1 | 1 superseded. Repair case closed |
| batch-3 | C12 | claim-updates page-5 | 1 completed. Repair case closed |
| batch-3 | C121 / TC121 | claim-updates page-6, F-C121-accepted | 1 completed, 1 opened. FIN-01 next. Verify the EUR 20.00 settlement for accepted request REQ-C121 |
| batch-3 | C17 | registers F-C17-2 | 1 completed. Repair case closed |
| batch-3 | C18 | registers F-C18-2, claim-updates page-4, claim-C18-r2 | 1 completed, 3 opened. FIN-01 next. Provide Finance disposition for COST-18 under TC018 |
| batch-3 | C19 | TC019-requested, TC019-confirmed, claim-updates page-2 | 3 opened. FIN-01 next. Provide Finance disposition for COST-19 under TC019 |
| batch-3 | C20 | registers F-C20-2 | 1 completed. FIN-01 next. Provide Finance resolution for REQ-C20 |
| batch-4 | C121 / TC121 | registers F-C121-1 | 1 completed. Repair case closed |
| batch-4 | C18 | F-C18-3 | 1 opened. FIN-01 next. Record the disposition of F-C18-3 on cancelled REQ-C18, revision 1 |
| batch-4 | C19 / TC019 | claim-updates page-7, registers F-C19-3, registers F-C19-4 | 3 completed. Repair case closed |
| batch-4 | C20 | registers F-C20-3 | 1 completed. Repair case closed |
| batch-5 | C116 | fx-delivery DEMO-FX-GBP-20260901 | 1 completed. FIN-01 next. Confirm the applicable cap for the destination, category, currency and paid date |
| batch-5 | C22 | fx-delivery DEMO-FX-GBP-20260901, initial-claims page-22, claim-C22-r1 | 1 completed, 3 opened. ADMIN-01 next. Obtain current administration decision |

## Unresolved work

| Case | Who acts next | Next action | Open steps | Issue references |
| --- | --- | --- | ---: | --- |
| C08 r1 | EMP-01 | Supply settled merchant payment proof | 1 | claim-C08-r1 |
| C10 r1 | FIN-01 | Obtain a scoped Finance eligibility exception or document the hold | 1 | claim-C10-r1 |
| C112 r1 | FIN-01 | Obtain a Finance eligibility disposition for this claim revision and cost | 1 | claim-C112-r1 |
| C113 r1 | EMP-03 | Provide a valid submission after employee payment | 1 | claim-C113-r1 |
| C114 r1 | EMP-03 | Supply settled merchant payment proof | 1 | claim-C114-r1 |
| C116 r1 | FIN-01 | Confirm the applicable cap for the destination, category, currency and paid date | 1 | claim-C116-r1 |
| C117 r1 | FIN-01 | Obtain a Finance eligibility disposition for this claim revision and cost | 1 | claim-C117-r1 |
| C119 r1 | DIR-01 | Obtain current director decision | 1 | claim-C119-r1 |
| C18 r2 / TC018 | FIN-01 | Record the disposition of F-C18-3 on cancelled REQ-C18, revision 1 | 5 | cancellation-TC018-costs, claim-C18-r2, finance-C18-late-transfer |
| C21 r1 | LEAD-01 | Obtain funding decision. | 1 | claim-C21-r1 |
| C22 r1 | ADMIN-01 | Obtain current administration decision | 3 | claim-C22-r1 |
| C23 r1 | FIN-01 | Confirm the applicable cap for the destination, category, currency and paid date | 1 | claim-C23-r1 |
| C25 r1 | FIN-01 | Obtain a scoped Finance eligibility exception or document the hold | 1 | claim-C25-r1 |
| C26 r1 | ADMIN-01 | Obtain current administration decision | 3 | claim-C26-r1 |

## Cancellation processes

| Process | Target | Status | Financial status | Next owner | Linked requests |
| --- | --- | --- | --- | --- | --- |
| TC122 | trip T122 | confirmed | no-financial-effect |  |  |
| TC121 | permit P121 | confirmed | resolved |  | REQ-C121 |
| TC018 | trip T18 | confirmed | unresolved | FIN-01 | REQ-C18 |
| TC019 | trip T19 | confirmed | resolved |  | REQ-C19 |

Claimless cancellation processes: TC122. Financially unresolved processes: TC018. Business confirmation does not itself cancel a Finance request.

## Provenance and limits

All five retained inputs are hash-bound in `sources.json`; each snapshot binds its predecessor. The final queue and report are local outputs. No booking, approval, request dispatch or money movement was performed.


## Follow-up evidence

The Travel Administration lead identifies `DW-D-2` as the business workflow contract for version-bound review responsibilities and handoffs, including independent trip and permit cancellation.

The lead identifies Review packets in the Decisions workbook as the location for the reviewed EUR entitlement and its calculation basis. The retained workbook contains a `Reviewed estimate (EUR)` field for permit estimates. In the claim packets the field is blank, and the packet contains no separate claim entitlement or calculation basis. The reviewer-visible claim amount therefore remains unrecorded in the retained records. Decision evidence preserves the locally calculated entitlement separately from the null reviewer-visible amount.

The answers are in the cumulative interview export at lines 275–295. [Interview transcript](../../../interviews/project-d-travel-expense-claim-20261129-0428.md), SHA-256 `f024c002b08abba9d76d34220f8c42104b6867270138869980fca1979ead3aab`. [Retained Decisions workbook](retained/registers.xlsx).
## Supplemental FX review

- batch-5 · Test fixture. [Retained FX record](replies/batch-5.json)

### C22 revision 1

| Expense | Original cost | EUR per unit | Calculated EUR |
| --- | ---: | ---: | ---: |
| COST-22 (transport) | GBP 45.00 | 1.17 | 52.65 |

Claim held, approval outstanding, EUR 0.00 paid.
Next owner **ADMIN-01**. Obtain current administration decision.

### C116 revision 1

| Expense | Original cost | EUR per unit | Calculated EUR |
| --- | ---: | ---: | ---: |
| COST-116-1 (lodging) | USD 50.00 | 0.9 | Pending |
| COST-116-2 (transport) | GBP 10.00 | 1.17 | 11.70 |

Claim held, approval outstanding, EUR 0.00 paid.
Next owner **FIN-01**. Confirm the applicable cap for the destination, category, currency and paid date for COST-116-1.
