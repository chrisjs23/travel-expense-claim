# Stage 5: later corrections and cancellations

This labelled offline replay continues the sealed `batch-2.json` state with
`batch-3.json` and `batch-4.json`. Each new snapshot binds its predecessor and
the retained five-source manifest. Claim Updates PDF pages 1–6 arrive in batch
3; page 7 arrives in batch 4. The retained workbook Review ledger, Review
packets, Finance activity and Travel cancellations tabs supply the other
observed facts. These are observed human and Finance actions, not actions sent
by this local workflow.

**Revalidation choice.** A new claim revision triggers a full check of its
current employee, trip, dates, evidence, money, exception, review packet and
approvals. Previous decisions remain in predecessor snapshots and
`superseded_decision_ids`; they do not authorize the new revision. A new trip
such as T09B or T18B is evaluated on its own authority. A confirmed
cancellation requires the exact cancellation-aware Finance cost disposition
and current reviews. An accepted request retains its original identity and
transfers until Finance supplies its actual status or resolution. This choice
follows POL-2026.2 and the C19 revision 2→3, whose EUR 80.00 amount stays
unchanged while its cancellation context changes.

| Branch | Batch 3 observation | Batch 4 observation |
| --- | --- | --- |
| C09, update page 1 | Revision 2 moves to T09B; current reviews and REQ-C09 acceptance restore readiness. | F-C09-1 settles EUR 80.00; closes. |
| C12, update page 5 | Version-bound Finance late-filing exception, new reviews and REQ-C12 acceptance. | F-C12-1 settles EUR 70.00; closes. |
| C24, update page 3 | Linked C03 prepaid COST-03 is excluded at EUR 0.00; new COST-24 supports EUR 50.00 and REQ-C24 is accepted. | F-C24-1 settles EUR 50.00; C03's earlier EUR 200.00 remains separate. |
| C17 | F-C17-2 authorizes retry after the failed attempt; no payment yet. | F-C17-3 settles EUR 100.00; closes. |
| C18, update page 4 | Revision 2 moves to T18B; Finance confirms cancellation of original REQ-C18, but current approvals are absent. | F-C18-3 reports EUR 100.00 on the cancelled original request. Payment is retained; claim remains held for current approvals and Finance disposition. |
| C19, update pages 2 and 7 | Revision 2 reduces obligation to EUR 80.00 via Finance exception and adjustment F-C19-2. TC019 is employee-requested and supervisor-confirmed, so its earlier review packet lacks cancellation context. EUR 100.00 remains paid; claim held at EUR -20.00 balance. | Revision 3 retains EUR 80.00 with TC019 cost disposition and new reviews. Linked refund F-C19-3 reduces net paid to EUR 80.00; Finance resolution F-C19-4 permits closure. |
| C20 | Linked refund F-C20-2 reduces net paid from EUR 110.00 to EUR 100.00, but the overpayment remains held. | Finance resolution F-C20-3 confirms the EUR 100.00 obligation; closes. |
| C121, update page 6 | Permit-only TC121 was confirmed before any request. Finance exception names TC121 and supports EUR 20.00; new cancellation-aware reviews and REQ-C121 acceptance establish the basis. | F-C121-1 settles EUR 20.00; closes. |

C16 and C120 finish their partial settlements in batch 3. The repeated
F-C01-1 Finance event and TC122 confirmation in batch 4 have identical payloads
apart from arrival batch and therefore have no extra effect. TC122 still has no
claim. The final snapshot contains 121 claims: 101 closed reimbursed, 18 held,
one withdrawn and one rejected. It admits 219 distinct Finance event IDs and
keeps cancellation IDs in their separate process records. TC018 remains
financially unresolved after the late transfer. No replacement request for
C18 has been accepted.

The final operational queue, CSV, report and full replay verification are
Stage 6 deliverables. The retained workbook has no native revision header;
`sources.json` binds its exact bytes.
