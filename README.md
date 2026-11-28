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

The [Stage 12 handoff](artifacts/runs/run-20261127-stage12-replay/report.md) is a labelled offline replay of Stage 11. Across 121 claims, authorized entitlement is EUR 11,934.15. Total confirmed payments less refunds are EUR 12,034.15. The EUR 100.00 difference belongs to C18’s unresolved late transfer. Outstanding accepted requests total EUR 0.00.

The [current claims](artifacts/runs/run-20261127-stage12-replay/claims.csv) and [repair queue](artifacts/runs/run-20261127-stage12-replay/repair-queue-batch-4.json) contain 14 held claims and 27 open work items. The [history](artifacts/runs/run-20261127-stage12-replay/repair-queue-history.json) records changed fields, batch references and verified partial responses. Travel Administration records employee explanations. Finance verifies explanations and owns discretionary dispositions for eligibility exceptions and cancellations affecting paid costs. Review [the audit plan](PLAN.md#audit-revision-process) for stage evidence.

## Verify the retained run

From the repository root after setup:

```bash
PYTHONPATH=skills/travel-expense-claim .venv/bin/python -m pytest -q tests
.venv/bin/python skills/travel-expense-claim/verify_ancestry.py artifacts/runs/run-20261127-stage12-replay
.venv/bin/python skills/travel-expense-claim/verify_capture.py artifacts/runs/run-20261127-stage12-replay
PYTHONPATH=skills/travel-expense-claim .venv/bin/python skills/travel-expense-claim/verify_run.py run-20261127-stage12-replay --replay
PYTHONPATH=skills/travel-expense-claim .venv/bin/python skills/travel-expense-claim/full_delivery.py artifacts/runs/run-20261127-stage12-replay
```

The ancestry check follows eight runs back to the fresh five-source capture. Its [erratum](artifacts/replay-errata.json) resolves the Stage 4 digest to the original batch 2 snapshot. All ten registers tabs identify business record set `SRC-D-3`. The workbook HTTP revision field remains null.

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

Inspect `capture-gaps.json` and `sources.json` **before** processing. The commands above apply to the supplied four arrival batches and policy version. If a required source is unavailable, partial, or has changed structure or rule version, retain the capture and gap with an owner, then stop affected processing and obtain clarification. A source read can succeed while still lacking native revision metadata or complete semantic coverage; compare page, tab and section inventories manually. Each processing command exclusively creates its output and refuses to overwrite a sealed snapshot. When source facts or corrected code would change a sealed result, create a new linked run with `replay.json` explaining its source run and reason, as the retained examples demonstrate. Do not edit old snapshots.

## Offline replay, repair and handoff

To reproduce the Stage 12 package, use a disposable checkout with setup complete. Choose an unused output ID. The example uses a new ID, so snapshot bindings will reflect that ID.

```bash
.venv/bin/python skills/travel-expense-claim/offline_replay.py run-20261127-stage11-replay run-local-replay --reason "Verify retained delivery and historical replay paths" --errata artifacts/replay-errata.json
```

The builder reserves the output directory exclusively. If interrupted, keep the partial directory for inspection and retry with a new ID. Use the same ID and reason in a clean scratch copy containing only the predecessor runs to reproduce the sealed package byte for byte.

`verify_run.py --replay` checks the retained inputs without network access or changed observation times. It fails on missing/corrupt predecessor state, source hash mismatch, dangling issue references, invalid links, or changed replay bytes. `full_delivery.py` accepts a matching retry after interruption and rejects changed sealed output. The tests cover both behaviors. A partial fresh capture remains a documented partial result; it is not processed as a complete run.

The queue is local. Each item identifies its subject, revision, missing fact, owner and next action. `repair_queue.apply_evidence` needs a caller-supplied validator tied to retained source facts before it can close an item; partial evidence can close only the exact item it proves. Later source batches are fixed observations, not replies caused by local queue drafts. Current unresolved work, including C18's late transfer on a cancelled request, remains with the owners in [report.md](artifacts/runs/run-20261127-stage12-replay/report.md). For a missing company rule, inaccessible source or unresolved business disposition, give the Travel Administration lead or facilitator the run ID, affected subject/revision, source locator, issue ID and evidence needed to resume.

The [implementation plan](PLAN.md) records stage decisions, verification and limitations. Entire hooks are configured for coding-session capture; confirm `entire status --json`, the commit's `Entire-Checkpoint` trailer and checkpoint availability when handing off a pushed revision. Entire records are separate from the original human interview export.
