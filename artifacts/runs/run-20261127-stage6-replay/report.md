# Travel expense operations handoff

Run `run-20261127-stage6-replay` is a labelled offline replay of the retained five-source capture. See `replay.json` and `sources.json` for provenance. Case clock and arrival boundaries come from the retained sources; this report is not a payment instruction.

## Current state

Batch `batch-4`: 121 claims; 101 closed-reimbursed, 18 held, 1 rejected, 1 withdrawn.
Known current obligations: EUR 13,354.16; confirmed net paid: EUR 12,034.15; known positive balances: EUR 1,370.01. 10 claims have unknown entitlement, so those totals do not imply complete settlement.
The exact current per-claim values, including blank unknown amounts and explicit zeroes, are in `claims.csv`.

## Batch-linked changes

| Batch | Claims | Finance IDs admitted | Open queue items | New items | Items leaving open queue |
| --- | ---: | ---: | ---: | ---: | ---: |
| batch-1 | 120 | 100 | 22 | 22 | 0 |
| batch-2 | 120 | 200 | 31 | 9 | 0 |
| batch-3 | 121 | 210 | 26 | 3 | 8 |
| batch-4 | 121 | 219 | 23 | 1 | 4 |

The full item IDs and snapshot hashes for each change are in `repair-queue-history.json`; batch-specific open views are `repair-queue-batch-1.json` through `repair-queue-batch-4.json`. An item leaving the open view reflects the next sealed source state or a superseded revision; inspect the two snapshots for its exact cause. No local draft sent a request.
See the predecessor run's `stage4-review.md` and `stage5-review.md` for the ordinary path and material branches. Its source run has `stage3-review.md`. `replay.json` names the predecessor run and explains the corrected current snapshot chain.

## Unresolved work

| Record | Reason | Owner | Evidence or action needed |
| --- | --- | --- | --- |
| claim-C08-r1 | Line evidence or monetary basis unresolved | Travel Administration | Supply current evidence, approval or Finance resolution |
| claim-C10-r1 | Required current claim approvals missing | Travel Administration | Supply current evidence, approval or Finance resolution |
| claim-C15-r1 | Required current claim approvals missing | Travel Administration | Supply current evidence, approval or Finance resolution |
| claim-C21-r1 | Required current claim approvals missing | Travel Administration | Supply current evidence, approval or Finance resolution |
| claim-C22-r1 | Line evidence or monetary basis unresolved | Travel Administration | Supply current evidence, approval or Finance resolution |
| claim-C23-r1 | Line evidence or monetary basis unresolved | Travel Administration | Supply current evidence, approval or Finance resolution |
| claim-C25-r1 | Required current claim approvals missing | Travel Administration | Supply current evidence, approval or Finance resolution |
| claim-C26-r1 | Required current claim approvals missing | Travel Administration | Supply current evidence, approval or Finance resolution |
| claim-C110-r1 | Line evidence or monetary basis unresolved | Travel Administration | Supply current evidence, approval or Finance resolution |
| claim-C111-r1 | Line evidence or monetary basis unresolved | Travel Administration | Supply current evidence, approval or Finance resolution |
| claim-C112-r1 | Line evidence or monetary basis unresolved | Travel Administration | Supply current evidence, approval or Finance resolution |
| claim-C113-r1 | Line evidence or monetary basis unresolved | Travel Administration | Supply current evidence, approval or Finance resolution |
| claim-C114-r1 | Line evidence or monetary basis unresolved | Travel Administration | Supply current evidence, approval or Finance resolution |
| claim-C116-r1 | Line evidence or monetary basis unresolved | Travel Administration | Supply current evidence, approval or Finance resolution |
| claim-C117-r1 | Line evidence or monetary basis unresolved | Travel Administration | Supply current evidence, approval or Finance resolution |
| claim-C118-r1 | Required current claim approvals missing | Travel Administration | Supply current evidence, approval or Finance resolution |
| claim-C119-r1 | Required current claim approvals missing | Travel Administration | Supply current evidence, approval or Finance resolution |
| cancellation-TC018-costs | Cancellation has an affected cost or commitment | Finance | Provide cost and accepted-request disposition after supervisor confirmation |
| finance-C110-unknown-entitlement | Confirmed payment has no supported entitlement yet | Finance | Reconcile actual transfer after Travel Administration establishes entitlement |
| finance-C111-unknown-entitlement | Confirmed payment has no supported entitlement yet | Finance | Reconcile actual transfer after Travel Administration establishes entitlement |
| claim-C18-r2 | Required current claim approvals missing | Travel Administration | Supply current evidence, approval or Finance resolution |
| finance-C18-late-transfer | Transfer arrived after Finance cancellation | Finance | Confirm actual request status and transfer disposition |

The current queue provides line-specific or separate Finance work for these issues. C18 has both missing current claim approvals and a late transfer on cancelled REQ-C18; the transfer stays in confirmed paid while Finance resolves it.

## Cancellation processes

| Process | Target | Status | Financial status | Next owner | Original requests |
| --- | --- | --- | --- | --- | --- |
| TC122 | trip T122 | confirmed | no-financial-effect |  |  |
| TC121 | permit T121 | confirmed | resolved |  |  |
| TC018 | trip T18 | confirmed | unresolved | Finance | REQ-C18 |
| TC019 | trip T19 | confirmed | resolved |  | REQ-C19 |

TC122 has no claim and no financial effect. TC018 remains unresolved. Business confirmation does not itself cancel a Finance request.

## Provenance and limits

All five retained inputs are hash-bound in `sources.json`; each snapshot binds its predecessor. The source workbook export has no native revision header, recorded in the capture gap. The final queue and report are local outputs. No booking, approval, request dispatch or money movement was performed.
