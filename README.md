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

The [audit revision plan](PLAN.md#audit-revision-process) tracks corrections to the results below. The Stage 6 figures describe the sealed historical replay. Stage 8 provides regression tests for the discrepancies found in that replay.

[`run-20261127-stage6-final-replay`](artifacts/runs/run-20261127-stage6-final-replay/report.md) is the last full historical delivery. The [Stage 10 snapshot](artifacts/runs/run-20261127-stage10-replay/batches/batch-4.json) includes the eligibility and budget corrections, obligation-linked prior costs and revision-bound Finance resolutions. Its `sources.json` binds all five retained source bytes; `replay.json` links the earlier sealed runs and explains the corrected snapshot chain. `batches/batch-1-intake.json` has a null predecessor; batches 1–4 each bind the preceding snapshot. [claims.csv](artifacts/runs/run-20261127-stage6-final-replay/claims.csv), [report.md](artifacts/runs/run-20261127-stage6-final-replay/report.md), and [repair-queue-history.json](artifacts/runs/run-20261127-stage6-final-replay/repair-queue-history.json) are derived from the same final state. Per-batch queue views are named `repair-queue-batch-1.json` through `repair-queue-batch-4.json`.

The final snapshot contains 121 claims: 101 closed reimbursed, 18 held, one withdrawn and one rejected. The report lists 22 owned issues and 23 current queue items. Amounts are integer EUR cents in snapshots and CSV; an unknown amount is JSON null or a blank CSV field, while known zero is `0`. The workbook export has no native revision header; its exact bytes are hash-bound and the gap is recorded.

## Verify the retained run

From the repository root after setup:

```bash
PYTHONPATH=skills/travel-expense-claim .venv/bin/python -m pytest -q tests
.venv/bin/python skills/travel-expense-claim/verify_capture.py artifacts/runs/run-20261127-stage10-replay
PYTHONPATH=skills/travel-expense-claim .venv/bin/python skills/travel-expense-claim/verify_run.py run-20261127-stage10-replay --replay
PYTHONPATH=skills/travel-expense-claim .venv/bin/python skills/travel-expense-claim/full_delivery.py artifacts/runs/run-20261127-stage6-final-replay
```

At Stage 10, the outstanding-accepted-requests report test still fails. The [Stage 10 manual checks](PLAN.md#stage-10) cover Finance replay, cancellation holds and current obligations. Expect five verified sources and a five-snapshot byte-identical replay with 121 claims and 16 open issues. The final command checks the seven historical Stage 6 delivery files.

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

Inspect `capture-gaps.json` and `sources.json` **before** processing. The commands above apply to the supplied four arrival batches and policy version. If a required source is unavailable, partial, or has changed structure or rule version, retain the capture and gap with an owner, then stop affected processing and obtain clarification. A source read can succeed while still lacking native revision metadata or complete semantic coverage; compare page, tab and section inventories manually. Each processing command exclusively creates its output and refuses to overwrite a sealed snapshot. When source facts or corrected code would change a sealed result, create a new linked run with `replay.json` explaining its source run and reason, as the retained examples demonstrate. Do not edit old snapshots.

## Offline replay, repair and handoff

`verify_run.py --replay` checks the retained inputs without network access or changed observation times. It fails on missing/corrupt predecessor state, source hash mismatch, dangling issue references, invalid links, or changed replay bytes. `full_delivery.py` accepts a matching retry after interruption and rejects changed sealed output. The tests cover both behaviors. A partial fresh capture remains a documented partial result; it is not processed as a complete run.

The queue is local. Each item identifies its subject, revision, missing fact, owner and next action. `repair_queue.apply_evidence` needs a caller-supplied validator tied to retained source facts before it can close an item; partial evidence can close only the exact item it proves. Later source batches are fixed observations, not replies caused by local queue drafts. Current unresolved work, including C18's late transfer on a cancelled request, remains with the owners in [report.md](artifacts/runs/run-20261127-stage6-final-replay/report.md). For a missing company rule, inaccessible source or unresolved business disposition, give the Travel Administration lead or facilitator the run ID, affected subject/revision, source locator, issue ID and evidence needed to resume.

The [implementation plan](PLAN.md) records stage decisions, verification and limitations. Entire hooks are configured for coding-session capture; confirm `entire status --json`, the commit's `Entire-Checkpoint` trailer and checkpoint availability when handing off a pushed revision. Entire records are separate from the original human interview export.
