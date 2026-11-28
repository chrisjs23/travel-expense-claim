# Travel expense operations handoff

Run `run-20261128-local-proposals`. Offline replay of `run-20261128-authorized-balances`. [Replay record](replay.json). Workbook record set `SRC-D-3`. HTTP revision header: unavailable. [Source manifest](sources.json).

## Reconciliation

Batch `batch-4` includes 121 claims. 2 closed-no-payment, 103 closed-reimbursed, 14 held, 1 rejected, 1 withdrawn.

| Measure | EUR |
| --- | ---: |
| Current authorized entitlement | 11,934.15 |
| Confirmed net paid on currently authorized claims | 11,934.15 |
| Authorized entitlement less corresponding net paid | 0.00 |
| Confirmed net paid without current claim authority | 100.00 |
| Held estimates without current authority | 1,470.01 |
| Accepted commitments including settled requests | 11,934.15 |

Outstanding accepted requests: EUR 0.00.
Total confirmed transfers less linked refunds across all claims: EUR 12,034.15.
Authorized entitlement less all confirmed net payments: EUR -100.00.
8 claims have unknown entitlement. [Current claim rows](claims.csv).
14 claims have a blank balance pending current authorization. See Unresolved work for owners and next actions. Paid cents include transfers on earlier requests.

## Local payment proposals

104 proposals prepared across all batches. 0 awaiting Finance acceptance. [Proposal history and accepted requests](batches/batch-4.json).

## Batch-linked changes

| Batch | Claims | Finance IDs admitted | Open queue items | New | Left open queue | Updated |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| batch-1 | 120 | 100 | 28 | 28 | 0 | 0 |
| batch-2 | 120 | 200 | 39 | 13 | 2 | 2 |
| batch-3 | 121 | 210 | 33 | 8 | 14 | 1 |
| batch-4 | 121 | 219 | 27 | 1 | 7 | 0 |

[Queue history and changes](repair-queue-history.json).
- [batch-1 open work](repair-queue-batch-1.json)
- [batch-2 open work](repair-queue-batch-2.json)
  - TC122-confirmed closed the supervisor confirmation for TC122. Financial status: no-financial-effect.
  - TC121-confirmed closed the supervisor confirmation for TC121. Financial status: unresolved.
- [batch-3 open work](repair-queue-batch-3.json)
- [batch-4 open work](repair-queue-batch-4.json)

## Unresolved work

| Subject and revision | Missing fact | Responsible person | Next action | Issue |
| --- | --- | --- | --- | --- |
| C08 r1 | Settled merchant payment proof missing | EMP-01 | Supply settled merchant payment proof | claim-C08-r1 |
| C10 r1 | Approved administration decision for claim revision 1 | ADMIN-01 | Obtain current administration decision | claim-C10-r1 |
| C10 r1 | Approved budget owner decision for claim revision 1 | LEAD-01 | Obtain current budget owner decision | claim-C10-r1 |
| C10 r1 | Approved supervisor decision for claim revision 1 | SUP-01 | Obtain current supervisor decision | claim-C10-r1 |
| C10 r1 | Finance disposition for P10 (late_permit) | FIN-01 | Obtain a scoped Finance eligibility exception or document the hold | claim-C10-r1 |
| C18 r2 | Approved administration decision for claim revision 2 | ADMIN-01 | Obtain current administration decision | claim-C18-r2 |
| C18 r2 | Approved budget owner decision for claim revision 2 | LEAD-01 | Obtain current budget owner decision | claim-C18-r2 |
| C18 r2 | Approved supervisor decision for claim revision 2 | SUP-01 | Obtain current supervisor decision | claim-C18-r2 |
| C21 r1 | Obtain funding decision. | LEAD-01 | Obtain funding decision. | claim-C21-r1 |
| C22 r1 | Exact Finance FX rate for employee payment date missing | FIN-01 | Supply the exact Finance rate on the employee payment date | claim-C22-r1 |
| C23 r1 | Applicable cap or positive documented units missing | FIN-01 | Confirm the applicable cap for the destination, category, currency and paid date | claim-C23-r1 |
| C25 r1 | Approved administration decision for claim revision 1 | ADMIN-01 | Obtain current administration decision | claim-C25-r1 |
| C25 r1 | Approved budget owner decision for claim revision 1 | LEAD-01 | Obtain current budget owner decision | claim-C25-r1 |
| C25 r1 | Approved supervisor decision for claim revision 1 | SUP-01 | Obtain current supervisor decision | claim-C25-r1 |
| C25 r1 | Finance disposition for P25 (permit_unapproved) | FIN-01 | Obtain a scoped Finance eligibility exception or document the hold | claim-C25-r1 |
| C26 r1 | Approved administration decision for claim revision 1 | ADMIN-01 | Obtain current administration decision | claim-C26-r1 |
| C26 r1 | Approved budget owner decision for claim revision 1 | LEAD-01 | Obtain current budget owner decision | claim-C26-r1 |
| C26 r1 | Approved supervisor decision for claim revision 1 | SUP-01 | Obtain current supervisor decision | claim-C26-r1 |
| C112 r1 | Late filing requires version-bound Finance exception | FIN-01 | Obtain a Finance eligibility disposition for this claim revision and cost | claim-C112-r1 |
| C113 r1 | Cost was submitted before employee payment | EMP-03 | Provide a valid submission after employee payment | claim-C113-r1 |
| C114 r1 | Settled merchant payment proof missing | EMP-03 | Supply settled merchant payment proof | claim-C114-r1 |
| C116 r1 | Applicable cap or positive documented units missing | FIN-01 | Confirm the applicable cap for the destination, category, currency and paid date | claim-C116-r1 |
| C116 r1 | Exact Finance FX rate for employee payment date missing | FIN-01 | Supply the exact Finance rate on the employee payment date | claim-C116-r1 |
| C117 r1 | Unknown category entertainment; Finance disposition needed | FIN-01 | Obtain a Finance eligibility disposition for this claim revision and cost | claim-C117-r1 |
| C119 r1 | Approved director decision for claim revision 1 | DIR-01 | Obtain current director decision | claim-C119-r1 |
| T18 r1 | Provide cost and accepted-request disposition after supervisor confirmation | FIN-01 | Provide cost and accepted-request disposition after supervisor confirmation | cancellation-TC018-costs |
| C18 r2 | Confirm actual request status and transfer disposition | FIN-01 | Confirm actual request status and transfer disposition | finance-C18-late-transfer |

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
