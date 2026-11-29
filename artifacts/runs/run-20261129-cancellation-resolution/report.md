# Travel expense operations handoff

Run `run-20261129-cancellation-resolution`. Offline replay of `run-20261128-arrival-admission`. [Replay record](replay.json). Workbook record set `SRC-D-3`. HTTP revision header: unavailable. [Source manifest](sources.json).

## Reconciliation

Batch `batch-4` includes 121 claims. 2 closed-no-payment, 103 closed-reimbursed, 14 held, 1 rejected, 1 withdrawn.

| Measure | EUR |
| --- | ---: |
| Current authorized entitlement | 11,934.15 |
| Confirmed net paid on currently authorized claims | 11,934.15 |
| Authorized entitlement less corresponding net paid | 0.00 |
| Confirmed net paid without current claim authority | 100.00 |
| Held estimates without current authority | 1,280.01 |
| Accepted commitments including settled requests | 11,934.15 |

Outstanding accepted requests: EUR 0.00.
Total confirmed transfers less linked refunds across all claims: EUR 12,034.15.
Authorized entitlement less all confirmed net payments: EUR -100.00.
10 claims have unknown entitlement. [Current claim rows](claims.csv).
14 claims have a blank balance pending current authorization. See Unresolved work for owners and next actions. Paid cents include transfers on earlier requests.

## Local payment proposals

104 proposals prepared across all batches. 0 awaiting Finance acceptance. [Proposal history and accepted requests](batches/batch-4.json).

## Batch-linked changes

| Batch | Open cases | Outstanding steps |
| --- | ---: | ---: |
| [batch-1](repair-queue-batch-1.json) | 17 | 21 |
| [batch-2](repair-queue-batch-2.json) | 19 | 28 |
| [batch-3](repair-queue-batch-3.json) | 17 | 27 |
| [batch-4](repair-queue-batch-4.json) | 15 | 23 |

[Case transitions and supporting records](repair-queue-history.json).

| Batch | Repair case | Evidence received | Result |
| --- | --- | --- | --- |
| batch-2 | TC122 | registers TC122-confirmed | 1 completed. Repair case closed |
| batch-2 | C121 / TC121 | registers TC121-confirmed | 1 completed. FIN-01 next. Provide a cost disposition for TC121 |
| batch-3 | C09 | claim-updates page-1 | 1 superseded. Repair case closed |
| batch-3 | C12 | claim-updates page-5 | 1 superseded. Repair case closed |
| batch-3 | C121 / TC121 | claim-updates page-6 | 1 completed, 1 superseded. Repair case closed |
| batch-3 | C17 | registers F-C17-2 | 1 completed. ADMIN-01 next. Address the recorded hold or return reason |
| batch-3 | C18 | claim-updates page-4, registers F-C18-2 | 1 superseded, 1 completed. FIN-01 next. Provide a cost disposition for TC018 |
| batch-3 | C20 | registers F-C20-2 | 1 completed. FIN-01 next. Provide Finance resolution for REQ-C20 |
| batch-4 | C19 / TC019 | claim-updates page-7, registers F-C19-3, registers F-C19-4 | 3 completed, 1 superseded. Repair case closed |
| batch-4 | C20 | registers F-C20-3 | 1 completed. Repair case closed |

## Unresolved work

| Case | Who acts next | Next action | Open steps | Issue references |
| --- | --- | --- | ---: | --- |
| C08 r1 | EMP-01 | Supply settled merchant payment proof | 1 | claim-C08-r1 |
| C10 r1 | FIN-01 | Obtain a scoped Finance eligibility exception or document the hold | 1 | claim-C10-r1 |
| C112 r1 | FIN-01 | Obtain a Finance eligibility disposition for this claim revision and cost | 1 | claim-C112-r1 |
| C113 r1 | EMP-03 | Provide a valid submission after employee payment | 1 | claim-C113-r1 |
| C114 r1 | EMP-03 | Supply settled merchant payment proof | 1 | claim-C114-r1 |
| C116 r1 | FIN-01 | Confirm the applicable cap for the destination, category, currency and paid date | 2 | claim-C116-r1 |
| C117 r1 | FIN-01 | Obtain a Finance eligibility disposition for this claim revision and cost | 1 | claim-C117-r1 |
| C119 r1 | DIR-01 | Obtain current director decision | 1 | claim-C119-r1 |
| C17 r1 | ADMIN-01 | Address the recorded hold or return reason | 1 |  |
| C18 r2 / TC018 | FIN-01 | Provide a cost disposition for TC018. Trace EUR 100.00 net paid (F-C18-3) on cancelled REQ-C18, revision 1, and record its disposition. Claim revision 2 on T18B still needs fresh approvals | 6 | cancellation-TC018-costs, claim-C18-r2, finance-C18-late-transfer |
| C21 r1 | LEAD-01 | Obtain funding decision. | 1 | claim-C21-r1 |
| C22 r1 | FIN-01 | Supply the exact Finance rate on the employee payment date | 1 | claim-C22-r1 |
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