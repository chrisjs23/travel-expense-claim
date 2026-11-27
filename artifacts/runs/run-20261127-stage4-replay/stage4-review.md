# Stage 4: Finance reconciliation at arrival batch 2

This is a labelled offline replay of the retained five-source capture in
`run-20261127-stage2-verified`. `replay.json` links the source run and the
superseded first Stage 4 snapshot. The authoritative local result here is
`batches/batch-2.json`; it links its preceding snapshot and source manifest
by SHA-256. Finance evidence comes from the retained workbook, Finance activity
tab, arrival batch 2. Business cancellation evidence comes from Travel
cancellations, arrival batch 2. No payment was sent by this workflow.

| Claim | Current obligation | Confirmed paid | Balance | Result and source activity |
| --- | ---: | ---: | ---: | --- |
| C01 | EUR 100.00 | EUR 100.00 | EUR 0.00 | Closed reimbursed; REQ-C01, F-C01-1 |
| C02 | EUR 540.00 | EUR 540.00 | EUR 0.00 | Closed reimbursed; REQ-C02, F-C02-1 |
| C16 | EUR 100.00 | EUR 40.00 | EUR 60.00 | Pending with Finance; F-C16-1 |
| C20 | EUR 100.00 | EUR 110.00 | EUR -10.00 | Held for Finance overpayment resolution; F-C20-1 |
| C120 | EUR 75.00 | EUR 30.00 | EUR 45.00 | Pending with Finance; F-C120-1 |
| C17 | EUR 100.00 | EUR 0.00 | EUR 100.00 | Failed attempt; new attempt needs Finance authorization; F-C17-1 |
| C18 | EUR 100.00 | EUR 0.00 | EUR 100.00 | Finance cancellation pending, business cancellation confirmed; F-C18-1, TC018 |
| C110/C111 | Unknown | EUR 25.00 each | Unknown | Held: exact FX missing; transfers F-C110-1/F-C111-1 retained for later reconciliation |

Across 120 claims, 93 are closed reimbursed, two are pending partial settlement,
23 are held, one is withdrawn and one rejected. TC122 is supervisor-confirmed
with no claim or financial effect. TC121 and TC018 are supervisor-confirmed but
still require Finance cost or accepted-request disposition. The confirmed
business cancellations do not themselves cancel a Finance request.

**Financial-completion choice.** Close reimbursed only when supported current
entitlement and approvals agree with confirmed net paid and no cancellation,
Finance resolution or other issue remains open. This stage accepts the
observed batch-2 Finance reconciliation and cancellation state only. Later
corrections, refunds, resolutions and full-delivery reporting belong to stages
5–6. An accepted request is not a transfer; a failed attempt and cancellation
request do not change paid amount. Partial settlement stays pending, and a
negative balance remains held for Finance.
