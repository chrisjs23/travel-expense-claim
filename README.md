# Travel expense claim

A local [Agent Skill](skills/travel-expense-claim/SKILL.md) for Alderbridge Consulting's travel reimbursement workflow. It captures the five native sources named in the human interview, builds sealed batch snapshots, reconciles observed Finance activity, and renders an operational queue and report. People retain approval, exception, request-dispatch and payment authority.

The original [Project D task](https://private-pecorino-70e.notion.site/Travel-expense-claim-Task-and-submission-3da0b700541e81249039eff895f77c98), [template repository](https://github.com/GitRollTraining/travel-expense-claim), [snapshot schema](snapshot.schema.json), [Entire setup lesson](https://classroom.google.com/c/ODcyMjA4NTkwNDk2/m/ODc0NzI2NzQzMzQ2/details), and [Project D in Work Sim](https://work-sim.catalyte.ai/s/project-d-travel-expense-claim) remain the entry points for scope and assessment.

**Interview rule.** You conduct the stakeholder interview yourself, and the questions are yours. Do not connect a coding agent or any other AI to the interview to run, script, or automate it. Export each session as its original complete Work Sim Markdown under `interviews/`; do not rewrite it. If an export is unavailable, contact the facilitator. The [complete interview export](interviews/project-d-travel-expense-claim-interview2.md) includes the five source locations and the follow-up on Finance decisions, handoff totals and workbook revisions.

## Setup

Use Python 3.10 or newer. From the repository root:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-stage2.txt
```

The pinned dependencies are `pypdf`, `openpyxl`, `jsonschema` and `pytest`. Processing uses local files and does not send requests or payments. `capture.py` needs network access to the five public native locations and attempts each one independently.

## Current retained result

The primary submission is `run-20261128-final-primary`. It consumes the four supplied arrivals, with four sealed business snapshots and the preparatory intake under `workpapers/`. The primary handoff shows 121 current claims, EUR 11,934.15 authorized and EUR 12,034.15 net paid. FIN-01 owns the EUR 100.00 late transfer on C18’s cancelled original request. The revised claim on T18B awaits fresh decisions. The separate fifth-batch FX demonstration uses a labelled test record. [Primary handoff](artifacts/runs/run-20261128-final-primary/report.md) · [Claims](artifacts/runs/run-20261128-final-primary/claims.csv) · [Operational case history](artifacts/runs/run-20261128-final-primary/repair-queue-history.json) · [Supplemental demonstration](artifacts/runs/run-20261128-fx-demonstration/report.md)

Verify the primary delivery and reopen the Finance case after setup.

```bash
.venv/bin/python skills/travel-expense-claim/verify_run.py run-20261128-final-primary --replay
.venv/bin/python skills/travel-expense-claim/verify_ancestry.py artifacts/runs/run-20261128-final-primary
.venv/bin/python skills/travel-expense-claim/trace.py artifacts/runs/run-20261128-final-primary C18 --current
```

The preceding replay rechecks materially revised claims. C19 closes on revision 3 with €80 net paid after Finance links the €20 refund to the original €100 transfer and resolves REQ-C19. The batch 4 snapshot retains the current reviews, cancellation finding and cost disposition. [Revision handoff](artifacts/runs/run-20261128-revision-review/report.md) · [Remediation evidence](AUDIT.md#verified-c19-revision-and-settlement)

The [local payment proposal handoff](artifacts/runs/run-20261128-local-proposals/report.md) records the preceding remediation result. New snapshots retain local drafts in `payment_proposals`, including their claim/trip revision, costs, approved amount, payee and decision IDs. `prepared_in` identifies the preparation batch. An observed Finance acceptance adds its event ID to the matching proposal and enters the same request ID in `requests`. An open draft carries no accepted commitment. The first draft for a claim uses `REQ-<claim_id>`, matching the supplied Finance references. New obligations after an earlier draft retain distinct IDs.

The [balance remediation handoff](artifacts/runs/run-20261128-authorized-balances/report.md) replays Stage 12 with the current-authorization balance rule. Its [claim rows](artifacts/runs/run-20261128-authorized-balances/claims.csv) show a known zero for C01 and a blank balance for C18 r2. The [remediation tracker](AUDIT.md#remediation-progress) records the decision and verification.

### Submitted Stage 12 result

The [Stage 12 handoff](artifacts/runs/run-20261127-stage12-replay/report.md) is a labelled offline replay of Stage 11. Across 121 claims, authorized entitlement is EUR 11,934.15. Total confirmed payments less refunds are EUR 12,034.15. The EUR 100.00 difference belongs to C18’s unresolved late transfer. Outstanding accepted requests total EUR 0.00.

The Stage 12 [claim rows](artifacts/runs/run-20261127-stage12-replay/claims.csv) and [repair queue](artifacts/runs/run-20261127-stage12-replay/repair-queue-batch-4.json) contain 14 held claims and 27 open work items. The [history](artifacts/runs/run-20261127-stage12-replay/repair-queue-history.json) records changed fields, batch references and verified partial responses. Travel Administration records employee explanations. Finance verifies explanations and owns discretionary dispositions for eligibility exceptions and cancellations affecting paid costs. Review [the audit plan](PLAN.md#audit-revision-process) for stage evidence.

## Verify the retained run

From the repository root after setup:

```bash
PYTHONPATH=skills/travel-expense-claim .venv/bin/python -m pytest -q tests
.venv/bin/python skills/travel-expense-claim/verify_ancestry.py artifacts/runs/run-20261128-final-primary
.venv/bin/python skills/travel-expense-claim/verify_capture.py artifacts/runs/run-20261128-final-primary
PYTHONPATH=skills/travel-expense-claim .venv/bin/python skills/travel-expense-claim/verify_run.py run-20261128-final-primary --replay
PYTHONPATH=skills/travel-expense-claim .venv/bin/python skills/travel-expense-claim/full_delivery.py artifacts/runs/run-20261128-final-primary
```

The ancestry check follows the linked deliveries back to the fresh five-source capture. Its [erratum](artifacts/replay-errata.json) resolves the Stage 4 digest to the original batch 2 snapshot. All ten registers tabs identify business record set `SRC-D-3`. The manifest records the workbook revision in `version` and the missing HTTP header separately in `http_last_modified`.

Expect five verified retained sources and a byte-identical five-snapshot replay with 121 claims and 16 open issues. The last command verifies seven sealed delivery outputs on retry. The [Stage 11 checks](PLAN.md#stage-11) include the batch-2 partial resolution and the source records for the final figures.

## Start a fresh run

Choose a **new** run ID. This example makes fresh reads from every interview-supplied location; do not use the retained replay as a substitute:

```bash
python3 skills/travel-expense-claim/capture.py run-YYYYMMDD-new
python3 skills/travel-expense-claim/verify_capture.py artifacts/runs/run-YYYYMMDD-new
PYTHONPATH=skills/travel-expense-claim .venv/bin/python skills/travel-expense-claim/first_batch.py run-YYYYMMDD-new
PYTHONPATH=skills/travel-expense-claim .venv/bin/python skills/travel-expense-claim/batch1.py run-YYYYMMDD-new
PYTHONPATH=skills/travel-expense-claim .venv/bin/python skills/travel-expense-claim/batch2.py run-YYYYMMDD-new
PYTHONPATH=skills/travel-expense-claim .venv/bin/python skills/travel-expense-claim/later_batches.py run-YYYYMMDD-new 3
PYTHONPATH=skills/travel-expense-claim .venv/bin/python skills/travel-expense-claim/later_batches.py run-YYYYMMDD-new 4
PYTHONPATH=skills/travel-expense-claim .venv/bin/python skills/travel-expense-claim/verify_run.py run-YYYYMMDD-new --replay
PYTHONPATH=skills/travel-expense-claim .venv/bin/python skills/travel-expense-claim/full_delivery.py artifacts/runs/run-YYYYMMDD-new
```

Inspect `capture-gaps.json` and `sources.json` **before** processing. The commands above apply to the supplied four arrival batches and policy version. If a required source is unavailable, partial, or has changed structure or rule version, retain the capture and gap with an owner, then stop affected processing and obtain clarification. Capture checks printed PDF pagination, required workbook tabs and linked Notion sections. A partial read preserves available bytes and records the missing scope, URL and owner. Review the native records for changed rules or missing records within an otherwise readable page or tab. Each processing command exclusively creates its output and refuses to overwrite a sealed snapshot. When source facts or corrected code would change a sealed result, create a new linked run with `replay.json` explaining its source run and reason, as the retained examples demonstrate. Do not edit old snapshots.

## Offline replay, repair and handoff

### Reopen a claim after an FX reply

The saved demonstration starts from the four supplied business batches. A labelled test delivery in batch 5 gives a rate of EUR 1.17 per GBP for 1 September 2026. On reopening C116, the operator sees its GBP 10.00 transport expense at EUR 11.70, its lodging expense pending, and FIN-01 responsible for the cap. The four-batch operations handoff still shows both missing facts. [Demonstration result](artifacts/runs/run-20261128-fx-demonstration/report.md#c116-revision-1) · [Original open cases](artifacts/runs/run-20261128-repair-cases/report.md#unresolved-work)

To repeat the demonstration, use a new output ID and open the resulting claim.

```bash
.venv/bin/python skills/travel-expense-claim/offline_replay.py run-20261128-repair-cases run-local-fx-demo --fx-delivery tests/fixtures/c116-demo-fx.json --reason "Demonstrate an incoming FX rate"
.venv/bin/python skills/travel-expense-claim/trace.py artifacts/runs/run-local-fx-demo C116 --current
.venv/bin/python skills/travel-expense-claim/verify_run.py run-local-fx-demo --replay
```

For an authorized Finance FX extract, pass its JSON file through the same command with a new run ID. Use the four native FX columns, the retained register version, the source locator, the next arrival batch and `source_kind` of `finance-export`. Use `test-fixture` for examples. The run retains the exact input bytes under `replies/`; the receiving snapshot binds their digest. Matching uses currency and employee payment date across open claims. An exact redelivery has no additional effect. A conflicting rate or a skipped arrival batch raises an error. For a later authorized arrival already represented by rows in a fresh native workbook or update binder, seal the previous batches first, then invoke `later_batches.py <run-id> <next-batch-number>` and `full_delivery.py artifacts/runs/<run-id>`. Finance resolutions and cancellations use their original native references. Standalone merchant-proof and cap extracts still require source-owner intake. Preserve their arrival and obtain a compatible native delivery before treating them as verified evidence. [Example input](tests/fixtures/c116-demo-fx.json)

### Reproduce the four supplied batches

To produce a linked delivery using the same native records as the primary submission, choose an unused output ID. New runs show a blank balance while current authorization is missing. A known balance uses the authorized amount minus confirmed net payments on the current revision or a request explicitly reconciled to it by Finance. The paid column retains all confirmed cash for the claim.

```bash
.venv/bin/python skills/travel-expense-claim/offline_replay.py run-20261128-final-primary run-local-replay --reason "Reproduce the four supplied arrivals"
```

The builder reserves the output directory exclusively. If interrupted, keep the partial directory for inspection and retry with a new ID. To reproduce the original Stage 12 delivery package byte for byte, use its documented commands from submitted revision `0a37701`.

`verify_run.py --replay` checks the retained inputs without network access or changed observation times. It fails on missing/corrupt predecessor state, source hash mismatch, dangling issue references, invalid links, or changed replay bytes. `full_delivery.py` accepts a matching retry after interruption and rejects changed sealed output. The tests cover both behaviors. For a partial capture, run `verify_capture.py artifacts/runs/<run-id> --replay` to recheck accessible bytes and list missing scopes and their owner. Dependent business processing resumes after the missing source arrives in a new capture.

The queue groups work by claim across revisions. A cancellation affecting one claim joins that case. An independent cancellation retains its own case. The report shows one next owner. Each step keeps its subject, revision, owner, missing fact and source. The case history records which step a reply proved and which earlier steps a new revision superseded. For a missing company rule, inaccessible source or unresolved business disposition, give the Travel Administration lead or facilitator the run ID, affected subject and revision, source locator, issue ID and evidence needed to resume. [Current open cases](artifacts/runs/run-20261128-final-primary/report.md#unresolved-work)

The [implementation plan](PLAN.md) records stage decisions, verification and limitations. Entire hooks are configured for coding-session capture; confirm `entire status --json`, the commit's `Entire-Checkpoint` trailer and checkpoint availability when handing off a pushed revision. Entire records are separate from the original human interview export.
