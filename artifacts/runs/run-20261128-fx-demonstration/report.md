# Isolated FX demonstration

This run uses an example rate to demonstrate how a claim changes when FX evidence arrives.

Run `run-20261128-fx-demonstration`. Offline replay of `run-20261128-repair-cases`. [Replay record](replay.json). Workbook record set `SRC-D-3`. HTTP revision header: unavailable. [Source manifest](sources.json).

## Reconciliation

Batch `batch-5` includes 121 claims. 2 closed-no-payment, 103 closed-reimbursed, 14 held, 1 rejected, 1 withdrawn.

| Measure | EUR |
| --- | ---: |
| Current authorized entitlement | 11,934.15 |
| Confirmed net paid on currently authorized claims | 11,934.15 |
| Authorized entitlement less corresponding net paid | 0.00 |
| Confirmed net paid without current claim authority | 100.00 |
| Held estimates without current authority | 1,522.66 |
| Accepted commitments including settled requests | 11,934.15 |

Outstanding accepted requests: EUR 0.00.
Total confirmed transfers less linked refunds across all claims: EUR 12,034.15.
Authorized entitlement less all confirmed net payments: EUR -100.00.
7 claims have unknown entitlement. [Current claim rows](claims.csv).
14 claims have a blank balance pending current authorization. See Unresolved work for owners and next actions. Paid cents include transfers on earlier requests.

## Local payment proposals

104 proposals prepared across all batches. 0 awaiting Finance acceptance. [Proposal history and accepted requests](batches/batch-5.json).

## Batch-linked changes

| Batch | Open cases | Outstanding steps |
| --- | ---: | ---: |
| [batch-1](repair-queue-batch-1.json) | 17 | 27 |
| [batch-2](repair-queue-batch-2.json) | 19 | 37 |
| [batch-3](repair-queue-batch-3.json) | 16 | 34 |
| [batch-4](repair-queue-batch-4.json) | 14 | 28 |
| [batch-5](repair-queue-batch-5.json) | 14 | 29 |

[Case transitions and supporting records](repair-queue-history.json).

| Batch | Repair case | Evidence received | Result |
| --- | --- | --- | --- |
| batch-2 | TC122 | registers TC122-confirmed | 1 completed. Repair case closed |
| batch-2 | C121 / TC121 | registers TC121-confirmed | 1 completed. FIN-01 next. Provide a cost disposition for TC121 |
| batch-3 | C09 | claim-updates page-1 | 1 superseded. Repair case closed |
| batch-3 | C12 | claim-updates page-5 | 1 superseded. Repair case closed |
| batch-3 | C121 / TC121 | claim-updates page-6 | 1 completed, 3 superseded. Repair case closed |
| batch-3 | C17 | registers F-C17-2 | 1 completed. Repair case closed |
| batch-3 | C18 | claim-updates page-4, registers F-C18-2 | 3 superseded, 1 completed. FIN-01 next. Provide a cost disposition for TC018 |
| batch-3 | C20 | registers F-C20-2 | 1 completed. FIN-01 next. Provide Finance resolution for REQ-C20 |
| batch-4 | C19 / TC019 | claim-updates page-7, registers F-C19-3, registers F-C19-4 | 3 completed, 3 superseded. Repair case closed |
| batch-4 | C20 | registers F-C20-3 | 1 completed. Repair case closed |
| batch-5 | C116 | fx-delivery DEMO-FX-GBP-20260901 | 1 completed. FIN-01 next. Confirm the applicable cap for the destination, category, currency and paid date |
| batch-5 | C22 | fx-delivery DEMO-FX-GBP-20260901 | 1 completed. ADMIN-01 next. Obtain current administration decision |

## Unresolved work

| Case | Who acts next | Next action | Open steps | Issue references |
| --- | --- | --- | ---: | --- |
| C08 r1 | EMP-01 | Supply settled merchant payment proof | 1 | claim-C08-r1 |
| C10 r1 | FIN-01 | Obtain a scoped Finance eligibility exception or document the hold | 4 | claim-C10-r1 |
| C112 r1 | FIN-01 | Obtain a Finance eligibility disposition for this claim revision and cost | 1 | claim-C112-r1 |
| C113 r1 | EMP-03 | Provide a valid submission after employee payment | 1 | claim-C113-r1 |
| C114 r1 | EMP-03 | Supply settled merchant payment proof | 1 | claim-C114-r1 |
| C116 r1 | FIN-01 | Confirm the applicable cap for the destination, category, currency and paid date | 1 | claim-C116-r1 |
| C117 r1 | FIN-01 | Obtain a Finance eligibility disposition for this claim revision and cost | 1 | claim-C117-r1 |
| C119 r1 | DIR-01 | Obtain current director decision | 1 | claim-C119-r1 |
| C18 r2 / TC018 | FIN-01 | Provide a cost disposition for TC018 | 6 | cancellation-TC018-costs, claim-C18-r2, finance-C18-late-transfer |
| C21 r1 | LEAD-01 | Obtain funding decision. | 1 | claim-C21-r1 |
| C22 r1 | ADMIN-01 | Obtain current administration decision | 3 | claim-C22-r1 |
| C23 r1 | FIN-01 | Confirm the applicable cap for the destination, category, currency and paid date | 1 | claim-C23-r1 |
| C25 r1 | FIN-01 | Obtain a scoped Finance eligibility exception or document the hold | 4 | claim-C25-r1 |
| C26 r1 | ADMIN-01 | Obtain current administration decision | 3 | claim-C26-r1 |

## Cancellation processes

| Process | Target | Status | Financial status | Next owner | Original requests |
| --- | --- | --- | --- | --- | --- |
| TC122 | trip T122 | confirmed | no-financial-effect |  |  |
| TC121 | permit P121 | confirmed | resolved |  |  |
| TC018 | trip T18 | confirmed | unresolved | Finance | REQ-C18 |
| TC019 | trip T19 | confirmed | resolved |  | REQ-C19 |

Claimless cancellation processes: TC122. Financially unresolved processes: TC018. Business confirmation does not itself cancel a Finance request.

## Provenance and limits

All five retained inputs are hash-bound in `sources.json`; each snapshot binds its predecessor. The final queue and report are local outputs. No booking, approval, request dispatch or money movement was performed.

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
