"""Open a claim in the latest handoff or render its original batch-one trace."""

import argparse
import hashlib
import json
from pathlib import Path

from workbook import load_registers
from receipts import load_receipts
from full_delivery import deliver


def current_claim(run, claim_id):
    """Read the latest claim and its next repair action from a sealed case-based handoff."""
    outputs = deliver(run, write=False)
    batch = max(int(p.stem.split("-")[-1]) for p in outputs if p.name.startswith("repair-queue-batch-"))
    path = run / f"repair-queue-batch-{batch}.json"
    if path.read_bytes() != outputs[path]:
        raise ValueError("Saved repair queue differs from the verified batch")
    state = json.loads((run / f"batches/batch-{batch}.json").read_bytes())
    if state.get("repair_queue_view") != "cases":
        raise ValueError("This handoff predates case-based queues")
    claim = next((c for c in state["claims"] if c["claim_id"] == claim_id), None)
    if claim is None:
        raise ValueError(f"Claim absent from this handoff: {claim_id}")
    case = next((c for c in json.loads(outputs[path]) if c["case_id"] == f"claim:{claim_id}"), {})
    test_evidence = any(json.loads(p.read_bytes()).get("fx_delivery", {}).get("source_kind") == "test-fixture"
                        for p in (run / "batches").glob("batch-*.json"))
    display_claim = {k: claim[k] for k in ("claim_id", "revision", "trip_id", "trip_revision", "status",
                     "allowed_cents", "authorized_cents", "paid_cents", "balance_cents", "lines", "decision_ids")}
    if state.get("operational_handoff") == "case-actions-v1":
        owner, action = claim["next_owner"], claim.get("next_action", claim["reason"] if claim["next_owner"] else None)
    else:
        owner, action = case.get("next_owner", claim["next_owner"]), case.get("next_action", claim["reason"])
    return dict(run_id=state["run_id"], batch_id=state["batch_id"], uses_test_evidence=test_evidence,
                next_owner=owner, next_action=action, claim=display_claim, steps=case.get("steps", []))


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
    parser.add_argument("--current", action="store_true", help="Print the latest saved claim and its repair steps")
    args = parser.parse_args()
    if args.current:
        print(json.dumps(current_claim(args.run, args.claim_id), indent=2, ensure_ascii=False))
        return
    result = trace_claim(args.run, args.claim_id)
    output = args.run / f"ordinary-path-{args.claim_id}.json"
    with output.open("x", encoding="utf-8") as file:
        json.dump(result, file, indent=2, default=str)
        file.write("\n")
    print(output)


if __name__ == "__main__":
    main()
