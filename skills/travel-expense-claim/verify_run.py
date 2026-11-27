"""Check source coverage, snapshot links and money; replay retained inputs offline."""

import argparse
import hashlib
import json
import shutil
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from jsonschema import Draft202012Validator

from batch1 import batch_one, cents
from batch2 import batch_two
from first_batch import first_batch
from later_batches import apply_batch
from receipts import load_receipts
from updates import read_updates
from workbook import load_registers


def _batches(run):
    numbers = sorted(int(path.stem.split("-")[1]) for path in (run / "batches").glob("batch-*.json")
                     if path.stem != "batch-1-intake")
    _require(numbers == list(range(1, len(numbers) + 1)),
             "Missing prior or current batch snapshot, or batches out of order")
    return ("batch-1-intake", *(f"batch-{number}" for number in numbers))


def _hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def verify_run(root, run_id):
    run = root / "artifacts/runs" / run_id
    manifest_path = run / "sources.json"
    manifest = json.loads(manifest_path.read_text())
    _require(manifest["run_id"] == run_id, "Source manifest run ID mismatch")
    sources = {x["source_id"]: x for x in manifest["files"]}
    _require(set(sources) == {"policy", "initial-claims", "claim-updates", "receipts", "registers"},
             "Five-source inventory mismatch")
    for source_id, item in sources.items():
        _require(item["status"] == "read" and item["path"] and item["sha256"],
                 f"Source unavailable: {source_id}")
        _require(_hash(run / item["path"]) == item["sha256"], f"Source hash mismatch: {source_id}")
    sheets = load_registers(run / sources["registers"]["path"])
    receipts = load_receipts(run / sources["receipts"]["path"])
    updates = read_updates(run / sources["claim-updates"]["path"])
    review_rows = {x["Decision reference"]: x for x in sheets["Review ledger"]}
    schema = json.loads((root / "snapshot.schema.json").read_text())
    validator = Draft202012Validator(schema)
    snapshots = []
    cost_ids = set()
    trip_ids = set()
    decisions = set()
    batches = _batches(run)
    for index, batch_id in enumerate(batches):
        path = run / "batches" / f"{batch_id}.json"
        _require(path.exists(), f"Missing prior or current snapshot: {path}")
        snapshot = json.loads(path.read_text())
        validator.validate(snapshot)
        _require(snapshot["run_id"] == run_id and snapshot["batch_id"] == batch_id,
                 f"Snapshot identity mismatch: {batch_id}")
        binding = snapshot["source_binding"]
        _require(_hash(path.parent / binding["path"]) == binding["sha256"],
                 f"Source binding mismatch: {batch_id}")
        if index == 0:
            _require(snapshot["predecessor"] is None, "Intake predecessor must be null")
        else:
            predecessor = snapshot["predecessor"]
            _require(predecessor["path"] == f"{batches[index - 1]}.json",
                     f"Wrong predecessor path: {batch_id}")
            _require(_hash(path.parent / predecessor["path"]) == predecessor["sha256"],
                     f"Predecessor hash mismatch: {batch_id}")
        issue_ids = {x["record_id"] for x in snapshot["issues"]}
        _require(len(issue_ids) == len(snapshot["issues"]), f"Duplicate issues: {batch_id}")
        _require(all(x["owner"] and x["resolution_needed"] for x in snapshot["issues"]),
                 f"Unowned issue: {batch_id}")
        claim_by_id = {x["claim_id"]: x for x in snapshot["claims"]}
        request_by_id = {x["request_id"]: x for x in snapshot["requests"]}
        _require(len(claim_by_id) == len(snapshot["claims"]), f"Duplicate claim: {batch_id}")
        _require(len(request_by_id) == len(snapshot["requests"]), f"Duplicate request: {batch_id}")
        for claim in snapshot["claims"]:
            trip_ids.add(claim["trip_id"])
            for line in claim["lines"]:
                cost_ids.add(line["cost_id"])
                _require(set(line["source_ids"]) <= set(sources),
                         f"Unknown line source: {claim['claim_id']}")
            _require(claim["balance_cents"] == (None if claim["allowed_cents"] is None else
                                                   claim["allowed_cents"] - claim["paid_cents"]),
                     f"Balance mismatch: {batch_id}/{claim['claim_id']}")
            if claim["status"] == "held":
                _require(claim["next_owner"] and
                         f"claim-{claim['claim_id']}-r{claim['revision']}" in issue_ids,
                         f"Held claim has no current owner/issue: {batch_id}/{claim['claim_id']}")
            decisions.update(claim["decision_ids"])
            for decision_id in claim["decision_ids"]:
                row = review_rows.get(decision_id)
                _require(row and row["Subject type"] == "claim"
                         and row["Subject reference"] == claim["claim_id"]
                         and int(row["Revision"]) == claim["revision"],
                         f"Claim decision link mismatch: {decision_id}")
        for request in snapshot["requests"]:
            _require(request["claim_id"] in claim_by_id, f"Orphan request: {request['request_id']}")
            decisions.update(request["decision_ids"])
            for decision_id in request["decision_ids"]:
                row = review_rows.get(decision_id)
                _require(row and row["Subject type"] == "claim"
                         and row["Subject reference"] == request["claim_id"]
                         and int(row["Revision"]) == request["revision"],
                         f"Request decision link mismatch: {decision_id}")
        cancellation_events = []
        for item in snapshot["travel_cancellations"]:
            trip_ids.add(item["trip_id"])
            _require(set(item["issue_record_ids"]) <= issue_ids,
                     f"Dangling cancellation issue: {batch_id}/{item['cancellation_id']}")
            _require(set(item["affected_claim_ids"]) <= set(claim_by_id),
                     f"Orphan affected claim: {item['cancellation_id']}")
            _require(set(item["original_request_ids"]) <= set(request_by_id),
                     f"Orphan original request: {item['cancellation_id']}")
            cancellation_events += item["admitted_cancellation_event_ids"]
        _require(len(cancellation_events) == len(set(cancellation_events)),
                 f"Duplicate cancellation event: {batch_id}")
        _require(not set(cancellation_events) & set(snapshot["admitted_event_ids"]),
                 f"Finance/cancellation event collision: {batch_id}")
        if batch_id != "batch-1-intake":
            arrival = int(batch_id.split("-")[1])
            finance_rows = {}
            cancellation_rows = {}
            for row in sorted(sheets["Finance activity"], key=lambda r: r["Arrival batch"]):
                if row["Arrival batch"] <= arrival:
                    finance_rows.setdefault(row["Activity reference"], row)
            for row in sorted(sheets["Travel cancellations"], key=lambda r: r["Arrival batch"]):
                if row["Arrival batch"] <= arrival:
                    cancellation_rows.setdefault(row["Cancellation activity reference"], row)
            _require(len(set(snapshot["admitted_event_ids"])) == len(snapshot["admitted_event_ids"]),
                     f"Duplicate admitted Finance event: {batch_id}")
            _require(set(snapshot["admitted_event_ids"]) <= set(finance_rows),
                     f"Finance event missing from source: {batch_id}")
            _require(set(finance_rows) - set(snapshot["admitted_event_ids"]) <= issue_ids,
                     f"Unowned unadmitted Finance event: {batch_id}")
            for event_id in snapshot["admitted_event_ids"]:
                row = finance_rows[event_id]
                request = request_by_id.get(row["Request reference"])
                _require(request and request["claim_id"] == row["Claim reference"]
                         and request["payee"] == row["Payee ID"]
                         and request["currency"] == row["Currency"],
                         f"Finance/request link mismatch: {batch_id}/{event_id}")
            _require(set(cancellation_events) <= set(cancellation_rows),
                     f"Cancellation event missing from source: {batch_id}")
            _require(set(cancellation_rows) - set(cancellation_events) <= issue_ids,
                     f"Unowned unadmitted cancellation event: {batch_id}")
            paid = Counter()
            for event_id in snapshot["admitted_event_ids"]:
                row = finance_rows[event_id]
                if row["Activity type"] == "settled":
                    paid[row["Claim reference"]] += cents(row["Amount (EUR)"])
                elif row["Activity type"] == "refund":
                    paid[row["Claim reference"]] -= cents(row["Amount (EUR)"])
            for claim_id, claim in claim_by_id.items():
                _require(claim["paid_cents"] == paid[claim_id],
                         f"Net paid mismatch: {batch_id}/{claim_id}")
        snapshots.append(snapshot)
    _require(decisions <= set(review_rows), "Decision ID missing from retained workbook")
    unrepresented = {x["Decision reference"] for x in sheets["Review ledger"]
                     if x["Subject type"] == "claim"} - decisions
    _require(unrepresented <= {x["record_id"] for snapshot in snapshots for x in snapshot["issues"]},
             "Unowned claim decision outside snapshot history")
    _require({x["Trip reference"] for x in sheets["Trips"]} == trip_ids,
             "Trip inventory not fully represented")
    _require(set(receipts) <= cost_ids, "Receipt without observed expense")
    _require({x["Expense reference"] for x in sheets["Merchant payments"]} <= cost_ids,
             "Merchant payment not linked to observed cost")
    for update in updates:
        _require(update["arrival_batch"] < len(snapshots),
                 f"Update arrival has no snapshot: {update['claim_id']}")
        state = snapshots[update["arrival_batch"]]
        current = next((x for x in state["claims"] if x["claim_id"] == update["claim_id"]), None)
        _require((current and current["revision"] == update["revision"])
                 or f"update-{update['claim_id']}-r{update['revision']}" in
                 {x["record_id"] for x in state["issues"]},
                 f"Update not represented or owned: {update['claim_id']} r{update['revision']}")
    return dict(snapshots=len(snapshots), claims=len(snapshots[-1]["claims"]),
                costs=len(cost_ids), receipts=len(receipts),
                finance_events=len(snapshots[-1]["admitted_event_ids"]),
                cancellation_events=len(cancellation_events), issues=len(snapshots[-1]["issues"]))


def replay_run(root, run_id):
    """Rebuild in a temporary root, preserving observed source times and bytes."""
    run = root / "artifacts/runs" / run_id
    verify_run(root, run_id)
    with TemporaryDirectory(prefix="travel-replay-") as temporary:
        scratch = Path(temporary)
        scratch_run = scratch / "artifacts/runs" / run_id
        scratch_run.mkdir(parents=True)
        shutil.copy2(root / "snapshot.schema.json", scratch / "snapshot.schema.json")
        shutil.copy2(run / "sources.json", scratch_run / "sources.json")
        shutil.copytree(run / "retained", scratch_run / "retained")
        first_batch(scratch, run_id)
        batch_one(scratch, run_id)
        batch_two(scratch, run_id)
        apply_batch(scratch, run_id, 3)
        apply_batch(scratch, run_id, 4)
        for batch_id in _batches(run):
            name = f"{batch_id}.json"
            _require((scratch_run / "batches" / name).read_bytes() ==
                     (run / "batches" / name).read_bytes(),
                     f"Offline replay changed sealed snapshot: {name}")
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    result = verify_run(args.root, args.run_id)
    if args.replay:
        replay_run(args.root, args.run_id)
    print("Verified run: " + ", ".join(f"{key}={value}" for key, value in result.items())
          + ("; byte-identical offline replay" if args.replay else ""))
