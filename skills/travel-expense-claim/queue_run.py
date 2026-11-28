"""Create the batch-linked local repair queue from retained evidence."""

import argparse
import hashlib
import json
from pathlib import Path

from receipts import load_receipts
from workbook import load_registers
from repair_queue import build_queue


def create_queue(run, write=True):
    snapshot_path = run / "batches/batch-1.json"
    snapshot_bytes = snapshot_path.read_bytes()
    snapshot = json.loads(snapshot_bytes)
    if snapshot.get("repair_queue_view") == "cases":
        from full_delivery import deliver, _seal
        path = run / "repair-queue-batch-1.json"
        payload = deliver(run, write=False)[path]
        if write:
            _seal(path, payload)
        return json.loads(payload)
    manifest = json.loads((run / "sources.json").read_text())
    files = {item["source_id"]: item for item in manifest["files"]}
    workbook = load_registers(run / files["registers"]["path"])
    receipts = load_receipts(run / files["receipts"]["path"])
    trips = {item["Trip reference"]: item for item in workbook["Trips"]}
    people = {item["Employee ID"]: item for item in workbook["People"]}
    merchant_ids = {item["Expense reference"] for item in workbook["Merchant payments"]
                    if item["Payment status"] == "settled"}
    actors = {}
    for claim in snapshot["claims"]:
        trip = trips[claim["trip_id"]]
        person = people[trip["Employee ID"]]
        actors[claim["claim_id"]] = dict(employee=person["Employee ID"],
                                         finance=person["Finance officer"],
                                         budget_owner=person["Budget owner"],
                                         administration=person["Administration reviewer"])
    facts = {line["cost_id"]: dict(receipt=line["cost_id"] in receipts,
                                   merchant=line["cost_id"] in merchant_ids)
             for claim in snapshot["claims"] for line in claim["lines"]}
    queue = build_queue(snapshot, actors, facts)
    if not write:
        return queue
    queue_path = run / "repair-queue-batch-1.json"
    with queue_path.open("x", encoding="utf-8") as output:
        json.dump(queue, output, indent=2)
        output.write("\n")
    history = [dict(run_id=snapshot["run_id"], batch_id=snapshot["batch_id"],
                    snapshot_sha256=hashlib.sha256(snapshot_bytes).hexdigest(),
                    action="initialized", open_items=len(queue),
                    item_ids=[item["item_id"] for item in queue])]
    history_path = run / "repair-queue-history.json"
    with history_path.open("x", encoding="utf-8") as output:
        json.dump(history, output, indent=2)
        output.write("\n")
    return queue


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    args = parser.parse_args()
    print(f"Created {len(create_queue(args.run))} open repair items")
