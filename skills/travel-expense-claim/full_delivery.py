"""Render the current CSV, operational queue and handoff from sealed snapshots."""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from claims_csv import render_claims
from receipts import load_receipts
from repair_queue import build_queue
from workbook import load_registers


def _json(value):
    return (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode()


def _seal(path, content):
    if path.exists():
        if path.read_bytes() != content:
            raise ValueError(f"Sealed output differs: {path}; create a linked new run")
        return
    with path.open("xb") as file:
        file.write(content)


def _queue(snapshot, sheets, receipts):
    trips = {x["Trip reference"]: x for x in sheets["Trips"]}
    people = {x["Employee ID"]: x for x in sheets["People"]}
    merchant = {x["Expense reference"] for x in sheets["Merchant payments"]
                if x["Payment status"] == "settled"}
    actors = {}
    for claim in snapshot["claims"]:
        person = people[trips[claim["trip_id"]]["Employee ID"]]
        actors[claim["claim_id"]] = dict(employee=person["Employee ID"],
                                         finance=person["Finance officer"],
                                         budget_owner=person["Budget owner"],
                                         administration=person["Administration reviewer"])
    facts = {line["cost_id"]: dict(receipt=line["cost_id"] in receipts,
                                   merchant=line["cost_id"] in merchant)
             for claim in snapshot["claims"] for line in claim["lines"]}
    queue = build_queue(snapshot, actors, facts)
    claim_by_id = {x["claim_id"]: x for x in snapshot["claims"]}
    for issue in snapshot["issues"]:
        issue_id = issue["record_id"]
        if issue_id.startswith("claim-"):
            claim = next((x for x in snapshot["claims"]
                          if issue_id == f"claim-{x['claim_id']}-r{x['revision']}"), None)
            if claim and any(x["subject_type"] == "claim" and x["subject_id"] == claim["claim_id"]
                             and x["revision"] == claim["revision"] for x in queue):
                continue
        if any(issue_id in x["item_id"] for x in queue):
            continue
        claim = next((x for key, x in claim_by_id.items() if key in issue_id.split("-")), None)
        queue.append(dict(item_id=f"issue:{issue_id}", subject_type="claim" if claim else "issue",
                          subject_id=claim["claim_id"] if claim else issue_id,
                          revision=claim["revision"] if claim else None,
                          run_id=snapshot["run_id"], batch_id=snapshot["batch_id"],
                          source_ids=["registers"], expected_source_ids=["registers"],
                          reason=issue["reason"], missing_fact=issue["resolution_needed"],
                          owner=issue["owner"], next_action=issue["resolution_needed"], status="open"))
    if len({x["item_id"] for x in queue}) != len(queue):
        raise ValueError("Duplicate queue item identity")
    if not all(x["owner"] for x in queue):
        raise ValueError("Queue item has no owner")
    return queue


def _report(run, snapshots, queues, history):
    final = snapshots[-1]
    counts = Counter(x["status"] for x in final["claims"])
    known = [x for x in final["claims"] if x["allowed_cents"] is not None]
    allowed = sum(x["allowed_cents"] for x in known)
    paid = sum(x["paid_cents"] for x in final["claims"])
    outstanding = sum(max(x["balance_cents"], 0) for x in known)
    unknown = sum(x["allowed_cents"] is None for x in final["claims"])
    def eur(amount):
        return f"{amount // 100:,}.{amount % 100:02d}"
    lines = ["# Travel expense operations handoff", "",
             f"Run `{run.name}` is a labelled offline replay of the retained five-source capture. "
             "See `replay.json` and `sources.json` for provenance. Case clock and arrival "
             "boundaries come from the retained sources; this report is not a payment instruction.", "",
             "## Current state", "",
             f"Batch `{final['batch_id']}`: {len(final['claims'])} claims; "
             + ", ".join(f"{count} {status}" for status, count in sorted(counts.items())) + ".",
             f"Known current obligations: EUR {eur(allowed)}; confirmed net paid: "
             f"EUR {eur(paid)}; known positive balances: EUR {eur(outstanding)}. "
             f"{unknown} claims have unknown entitlement, so those totals do not imply complete settlement.",
             "The exact current per-claim values, including blank unknown amounts and explicit zeroes, are in `claims.csv`.",
             "", "## Batch-linked changes", "",
             "| Batch | Claims | Finance IDs admitted | Open queue items | New items | Items leaving open queue |",
             "| --- | ---: | ---: | ---: | ---: | ---: |"]
    for snapshot, queue, entry in zip(snapshots, queues, history):
        lines.append(f"| {snapshot['batch_id']} | {len(snapshot['claims'])} | "
                     f"{len(snapshot['admitted_event_ids'])} | {len(queue)} | "
                     f"{len(entry['new_item_ids'])} | {len(entry['left_open_queue_item_ids'])} |")
    lines += ["", "The full item IDs and snapshot hashes for each change are in "
              "`repair-queue-history.json`; batch-specific open views are "
              f"`repair-queue-batch-1.json` through `repair-queue-{final['batch_id']}.json`. "
              "An item leaving the open view reflects the next sealed source state or a superseded "
              "revision; inspect the two snapshots for its exact cause. No local draft sent a request.",
              "See the linked source run's review artifacts for the ordinary path "
              "and material branches. `replay.json` identifies that run and explains "
              "the current snapshot chain.",
              "", "## Unresolved work", "",
              "| Record | Reason | Owner | Evidence or action needed |",
              "| --- | --- | --- | --- |"]
    for issue in final["issues"]:
        cells = [issue[key].replace("|", "\\|").replace("\n", " ")
                 for key in ("record_id", "reason", "owner", "resolution_needed")]
        lines.append("| " + " | ".join(cells) + " |")
    lines += ["", "The current queue provides line-specific or separate Finance work for these issues. "
              "Confirmed transfers remain in paid amounts while their dispositions are unresolved.",
              "", "## Cancellation processes", "",
              "| Process | Target | Status | Financial status | Next owner | Original requests |",
              "| --- | --- | --- | --- | --- | --- |"]
    for item in final["travel_cancellations"]:
        lines.append(f"| {item['cancellation_id']} | {item['target_type']} {item['trip_id']} | "
                     f"{item['status']} | {item['financial_status']} | {item['next_owner'] or ''} | "
                     f"{', '.join(item['original_request_ids'])} |")
    no_claim = [x["cancellation_id"] for x in final["travel_cancellations"] if not x["affected_claim_ids"]]
    unresolved = [x["cancellation_id"] for x in final["travel_cancellations"]
                  if x["financial_status"] == "unresolved"]
    lines += ["", "Claimless cancellation processes: " + (", ".join(no_claim) or "none") + ". "
              "Financially unresolved processes: " + (", ".join(unresolved) or "none") + ". "
              "Business confirmation does not itself cancel a Finance request.",
              "", "## Provenance and limits", "",
              "All five retained inputs are hash-bound in `sources.json`; each snapshot binds its predecessor. "
              "The source workbook export has no native revision header, recorded in the capture gap. "
              "The final queue and report are local outputs. No booking, approval, request dispatch or "
              "money movement was performed.", ""]
    return "\n".join(lines).encode()


def deliver(run, write=True):
    manifest = json.loads((run / "sources.json").read_text())
    files = {x["source_id"]: x for x in manifest["files"]}
    workbook_path = run / files["registers"]["path"]
    receipts_path = run / files["receipts"]["path"]
    for item, path in ((files["registers"], workbook_path), (files["receipts"], receipts_path)):
        if hashlib.sha256(path.read_bytes()).hexdigest() != item["sha256"]:
            raise ValueError(f"Source hash mismatch: {item['source_id']}")
    sheets = load_registers(workbook_path)
    receipts = load_receipts(receipts_path)
    snapshots = []
    queues = []
    history = []
    previous_ids = set()
    batch_numbers = sorted(int(path.stem.split("-")[1]) for path in (run / "batches").glob("batch-*.json")
                           if path.stem != "batch-1-intake")
    if batch_numbers != list(range(1, len(batch_numbers) + 1)):
        raise ValueError("Batch snapshots are missing or out of order")
    for batch in batch_numbers:
        snapshot_path = run / "batches" / f"batch-{batch}.json"
        snapshot = json.loads(snapshot_path.read_text())
        queue = _queue(snapshot, sheets, receipts)
        ids = {x["item_id"] for x in queue}
        history.append(dict(run_id=manifest["run_id"], batch_id=snapshot["batch_id"],
                            snapshot_sha256=hashlib.sha256(snapshot_path.read_bytes()).hexdigest(),
                            open_item_count=len(queue), new_item_ids=sorted(ids - previous_ids),
                            left_open_queue_item_ids=sorted(previous_ids - ids),
                            continued_item_ids=sorted(ids & previous_ids)))
        snapshots.append(snapshot)
        queues.append(queue)
        previous_ids = ids
    outputs = {run / f"repair-queue-batch-{batch}.json": _json(queue)
               for batch, queue in enumerate(queues, 1)}
    outputs[run / "repair-queue-history.json"] = _json(history)
    outputs[run / "claims.csv"] = render_claims(snapshots[-1]).encode()
    outputs[run / "report.md"] = _report(run, snapshots, queues, history)
    if write:
        # A retry after interruption may find matching outputs. A differing
        # sealed output always needs a linked new run.
        for path, data in outputs.items():
            _seal(path, data)
    return outputs


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    args = parser.parse_args()
    outputs = deliver(args.run)
    print(f"Verified or wrote {len(outputs)} outputs in {args.run}")
