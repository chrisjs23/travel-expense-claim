"""Render one claim's source-bound ordinary-path trace."""

import argparse
import hashlib
import json
from pathlib import Path

from workbook import load_registers
from receipts import load_receipts


def trace_claim(run: Path, claim_id: str) -> dict:
    snapshot_path = run / "batches/batch-1.json"
    snapshot = json.loads(snapshot_path.read_text())
    manifest_path = run / "sources.json"
    assert snapshot["source_binding"]["sha256"] == hashlib.sha256(manifest_path.read_bytes()).hexdigest()
    manifest = json.loads(manifest_path.read_text())
    files = {item["source_id"]: item for item in manifest["files"]}
    workbook = load_registers(run / files["registers"]["path"])
    receipts = load_receipts(run / files["receipts"]["path"])
    claim = next(item for item in snapshot["claims"] if item["claim_id"] == claim_id)
    trip = next(item for item in workbook["Trips"] if item["Trip reference"] == claim["trip_id"])
    people = next(item for item in workbook["People"] if item["Employee ID"] == trip["Employee ID"])
    decisions = {item["Decision reference"]: item for item in workbook["Review ledger"]}
    packets = {item["Decision reference"]: item for item in workbook["Review packets"]}
    payments = {item["Expense reference"]: item for item in workbook["Merchant payments"]}
    request = next((item for item in snapshot["requests"] if item["claim_id"] == claim_id), None)
    events = [item for item in workbook["Finance activity"]
              if item["Arrival batch"] == 1 and item["Claim reference"] == claim_id
              and item["Activity reference"] in snapshot["admitted_event_ids"]]
    permit_decisions = [
        dict(ledger=item, packet=packets[item["Decision reference"]])
        for item in workbook["Review ledger"]
        if item["Arrival batch"] == 1 and item["Subject type"] == "permit"
        and item["Subject reference"] == trip["Permit reference"]
    ]
    lines = []
    for line in claim["lines"]:
        cost_id = line["cost_id"]
        lines.append(dict(finding=line, receipt=receipts.get(cost_id),
                          merchant_payment=payments.get(cost_id)))
    return dict(run_id=snapshot["run_id"], batch_id=snapshot["batch_id"],
                snapshot_path="batches/batch-1.json",
                source_binding=snapshot["source_binding"],
                claim=claim, employee=people, trip=trip, lines=lines,
                decisions=[dict(ledger=decisions[item], packet=packets[item])
                           for item in claim["decision_ids"]],
                permit_decisions=permit_decisions,
                request=request, finance_events=events)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("claim_id")
    args = parser.parse_args()
    result = trace_claim(args.run, args.claim_id)
    output = args.run / f"ordinary-path-{args.claim_id}.json"
    with output.open("x", encoding="utf-8") as file:
        json.dump(result, file, indent=2, default=str)
        file.write("\n")
    print(output)


if __name__ == "__main__":
    main()
