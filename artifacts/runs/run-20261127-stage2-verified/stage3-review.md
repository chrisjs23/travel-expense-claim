# Batch 1 ordinary path and repair work

Run `run-20261127-stage2-verified`, batch `batch-1`. The [sealed snapshot](batches/batch-1.json) binds [sources.json](sources.json). The [queue](repair-queue-batch-1.json) has 22 open items, and its [history](repair-queue-history.json) records initialization with this run, batch and snapshot hash.

## Connected ordinary path

[C01](ordinary-path-C01.json) is a domestic trip T01. COST-01 has a matching receipt and settled employee-to-merchant payment. Its reviewed entitlement is EUR 100.00. Administration, budget owner and supervisor approved the current claim, and Finance accepted REQ-C01 for EUR 100.00. No reimbursement transfer arrived in batch 1, so paid is EUR 0.00 and balance is EUR 100.00. Finance owns settlement observation.

[C02](ordinary-path-C02.json) is international trip T02 with permit P02. The permit has current administration, budget owner, supervisor and director approvals. COST-02 has a matching USD receipt and settled merchant proof; Finance's payment-date rate produces EUR 540.00. The three claim roles approved C02, and Finance accepted REQ-C02 for EUR 540.00. No reimbursement transfer arrived in batch 1, so paid is EUR 0.00 and balance is EUR 540.00.

## Repair and partial evidence

The queue groups work by claim or cancellation subject and exact revision. C08 needs settled merchant payment proof from EMP-01. C09 needs revised trip evidence from EMP-01 after the budget owner's return. C21 needs LEAD-01's funding decision. C110 and C111 need exact Finance FX rates from FIN-01. Cancellation TC121 has a separate Finance cost-disposition item for FIN-01, while supervisor confirmation remains pending. These subjects retain their source, run and batch references in the queue.

A partial response closes only its matching queue item after a source-specific validator confirms its record, subject and revision. It does not clear another line, return reason or claim status. No real response has been consumed in this run. Later supplied batches remain fixed inputs, independent of these local queue items.
