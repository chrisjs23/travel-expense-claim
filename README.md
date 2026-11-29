# Travel expense claim

A local [Agent Skill](skills/travel-expense-claim/SKILL.md) for Alderbridge Consulting's travel reimbursement workflow. It captures the five native sources named in the human interview, builds sealed batch snapshots, reconciles observed Finance activity, and renders an operational queue and report. People retain approval, exception, request-dispatch and payment authority.

The original [Project D task](https://private-pecorino-70e.notion.site/Travel-expense-claim-Task-and-submission-3da0b700541e81249039eff895f77c98), [template repository](https://github.com/GitRollTraining/travel-expense-claim), [snapshot schema](snapshot.schema.json), [Entire setup lesson](https://classroom.google.com/c/ODcyMjA4NTkwNDk2/m/ODc0NzI2NzQzMzQ2/details), and [Project D in Work Sim](https://work-sim.catalyte.ai/s/project-d-travel-expense-claim) remain the entry points for scope and assessment.

**Interview rule.** You conduct the stakeholder interview yourself, and the questions are yours. Do not connect a coding agent or any other AI to the interview to run, script, or automate it. Export each session as its original complete Work Sim Markdown under `interviews/`; do not rewrite it. If an export is unavailable, contact the facilitator. The [final Work Sim export](interviews/project-d-travel-expense-claim-20261129-0428.md) contains the five native locations and the follow-up answers. The [earlier export](interviews/history/project-d-travel-expense-claim-interview2.md) preserves the interview as it stood when the historical runs were built.

## Setup

Use Python 3.10 or newer. Run these commands from the repository root.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-stage2.txt
```

For fresh capture, install the headless browser used to open the public policy. On a minimal Linux host the browser also needs its system libraries. The Playwright dependency installer can install them with system-administrator permission. [Playwright browser installation](https://playwright.dev/python/docs/browsers)

```bash
.venv/bin/python -m playwright install chromium --only-shell
# For a Linux host reporting missing browser libraries
.venv/bin/python -m playwright install-deps chromium
```

## Corrected handoff and verification

The four supplied batches have 121 final claims and 14 active repair cases. Payable and outstanding accepted commitments are both €0.00. Known held entitlement is €1,280.01. Ten claims have unknown totals, with €60.00 supported on individual lines. C18’s €100.00 late transfer accounts for the difference between €12,034.15 net paid and €11,934.15 reconciled to current authorization. Available budget is €2,965.85. [Report](artifacts/runs/run-20261129-corrected-handoff/report.md) · [CSV](artifacts/runs/run-20261129-corrected-handoff/claims.csv) · [Final repair queue](artifacts/runs/run-20261129-corrected-handoff/repair-queue-batch-4.json) · [Handoff evidence](PLAN.md#stage-6-verify-clean-operation-and-prepare-the-submission)

```bash
run=run-20261129-corrected-handoff
skill=skills/travel-expense-claim
.venv/bin/python "$skill/verify_ancestry.py" "artifacts/runs/$run"
.venv/bin/python "$skill/verify_capture.py" "artifacts/runs/$run"
.venv/bin/python "$skill/verify_run.py" "$run" --replay
.venv/bin/python "$skill/full_delivery.py" "artifacts/runs/$run"
.venv/bin/python "$skill/trace.py" "artifacts/runs/$run" C18 --current
PYTHONPATH="$skill" .venv/bin/python -m pytest -q tests
```

Expect five retained source files, four byte-identical business snapshots, 203 costs, 219 Finance events, eight cancellation events, 16 issues and seven matching output files. The intake at `workpapers/batch-1-intake.json` records preliminary claims. Batch 1 has a null predecessor. Batches 2–4 bind their predecessors and all four bind the source manifest. The registers identify business record set SRC-D-3 on all ten tabs. [Source manifest](artifacts/runs/run-20261129-corrected-handoff/sources.json) · [Implementation revision and replay origin](artifacts/runs/run-20261129-corrected-handoff/replay.json)

The independent [fresh source check](artifacts/runs/run-20261129-fresh-source-check/sources.json) read all five locations. Its [report](artifacts/runs/run-20261129-fresh-source-check/report.md) shows the same outcomes.

## Start a fresh run

Choose an unused ID. Capture opens the interview’s public policy in Chromium and requests the three original PDFs and the workbook export. Each source has its own UTC observation time. The policy retains each linked native block’s literal bytes and a page index. Check the manifest and the missing scopes before consuming any batch.

```bash
run=run-local-fresh
skill=skills/travel-expense-claim
.venv/bin/python "$skill/capture.py" "$run"
.venv/bin/python "$skill/verify_capture.py" "artifacts/runs/$run" --replay
```

For a complete, compatible capture, process the four supplied arrivals in order.

```bash
.venv/bin/python "$skill/first_batch.py" "$run" &&
.venv/bin/python "$skill/batch1.py" "$run" &&
.venv/bin/python "$skill/batch2.py" "$run" &&
.venv/bin/python "$skill/later_batches.py" "$run" 3 &&
.venv/bin/python "$skill/later_batches.py" "$run" 4 &&
.venv/bin/python "$skill/verify_run.py" "$run" --replay &&
.venv/bin/python "$skill/full_delivery.py" "artifacts/runs/$run"
```

If a source is inaccessible, partial or incompatible, preserve the run and read `sources.json` and `capture-gaps.json`. Give the named source owner or facilitator the run ID, URL, locator and error. Retry fresh capture with a new ID when access or evidence is available. The intake command checks source compatibility before sealing a workpaper.

## Offline replay and recovery

A labelled offline replay uses the source’s retained bytes and original observation times. Run this from the committed implementation checkout to record its Git revision.

```bash
.venv/bin/python skills/travel-expense-claim/offline_replay.py run-20261129-operational-handoff run-local-replay --record-implementation --reason "Verify the reviewed four-batch handoff"
```

If rendering stops, rerun `full_delivery.py` for that run. It computes the whole delivery, publishes complete files exclusively and checks already published bytes. An interrupted batch builder or a differing sealed output requires a new run ID. If a predecessor is missing or corrupt, preserve the failed run, identify the last intact source run in its replay record, and verify that source with `verify_ancestry.py` and `verify_run.py --replay`. Run `offline_replay.py` from that verified source into a new ID, naming the failed run and cause in `--reason`. If source history is missing, give Travel Administration the affected path, expected hash and last verified cutoff. [Recovery checks](tests/test_stage6_package.py)

To reproduce the published package with the same ID, create an empty checkout of implementation revision `6c01cb1a871f94990ef0e39c9937e7ab8a83d51c` in a new directory. This revision includes the reviewed source run. Set up its virtual environment as above, then run the following command there. Compare the resulting directory with the published run using `diff -qr`. All 19 files should match.

```bash
.venv/bin/python skills/travel-expense-claim/offline_replay.py run-20261129-operational-handoff run-20261129-corrected-handoff --record-implementation --reason "Stage 6 verified four-batch handoff from the retained observations reviewed in stage 5"
```

## Reopen a repair case

Each case records the next owner and action and the evidence needed for every outstanding step. A material correction requires current reviews. Prior money remains linked to its original request. The CSV reason includes the selected action. The report links each batch’s queue and the evidence behind significant transitions. For example, FIN-01 owns the disposition of F-C18-3 on REQ-C18 revision 1, while C18 revision 2 still needs its own approvals.

The isolated C116 demonstration applies the supplied test rate on the employee payment date. COST-116-2 becomes €11.70. The lodging cap for COST-116-1 remains open with FIN-01 and the claim remains held. [Demonstration](artifacts/runs/run-20261129-c116-fx-handoff/report.md#c116-revision-1) · [Rate fixture](tests/fixtures/c116-demo-fx.json)

```bash
.venv/bin/python skills/travel-expense-claim/offline_replay.py run-20261129-corrected-handoff run-local-fx-demo --fx-delivery tests/fixtures/c116-demo-fx.json --reason "Demonstrate an incoming FX rate"
.venv/bin/python skills/travel-expense-claim/trace.py artifacts/runs/run-local-fx-demo C116 --current
```

For a genuine Finance FX extract, supply its four native rate fields, register version, locator, next arrival batch and `source_kind` of `finance-export`. An identical reply has one effect. A conflicting rate or skipped arrival raises an error. For a later native register or binder delivery already captured in a run, seal the prior cutoffs and run `later_batches.py <run-id> <arrival-number>`, followed by `full_delivery.py`. Merchant proof and cap corrections require a compatible native source delivery. Travel Administration owns missing policy or process evidence. Finance owns eligibility exceptions and unresolved cash.
