"""Create the batch-linked local repair queue from retained evidence."""

import argparse
import hashlib
import json
from pathlib import Path

from receipts import load_receipts
from workbook import load_registers
from repair_queue import apply_evidence, build_queue
from case_queue import advance_cases
from eligibility import line_proof


def _queue(snapshot, sheets, receipts):
    trips = {x["Trip reference"]: x for x in sheets["Trips"]}
    people = {x["Employee ID"]: x for x in sheets["People"]}
    actors = {}
    for claim in snapshot["claims"]:
        person = people[trips[claim["trip_id"]]["Employee ID"]]
        actors[claim["claim_id"]] = dict(employee=person["Employee ID"],
                                         finance=person["Finance officer"],
                                         budget_owner=person["Budget owner"], supervisor=person["Supervisor"],
                                         director=person["Director"],
                                         administration=person["Administration reviewer"])
    if snapshot.get("operational_handoff") == "case-actions-v1":
        evidence = {(c["claim_id"], line["cost_id"]): line_proof(c, line, sheets, receipts)
                    for c in snapshot["claims"] for line in c["lines"] if line["status"] == "unresolved"}
        queue = build_queue(snapshot, actors, evidence_facts=evidence)
    else:
        merchant = {x["Expense reference"] for x in sheets["Merchant payments"] if x["Payment status"] == "settled"}
        facts = {line["cost_id"]: dict(receipt=line["cost_id"] in receipts, merchant=line["cost_id"] in merchant)
                 for claim in snapshot["claims"] for line in claim["lines"]}
        queue = build_queue(snapshot, actors, facts)
    for c in snapshot["travel_cancellations"]:
        if c["status"] != "requested":
            continue
        target = c["target_type"]
        queue.append(dict(item_id=f"cancellation:{c['cancellation_id']}:confirmation",
                          subject_type=target, subject_id=c[f"{target}_id"], revision=c[f"{target}_revision"],
                          run_id=snapshot["run_id"], batch_id=snapshot["batch_id"], status="open",
                          cancellation_id=c["cancellation_id"], initiation_id=c["admitted_cancellation_event_ids"][0],
                          source_ids=["registers"], expected_source_ids=["registers"], owner=c["next_owner"],
                          reason="Employee requested cancellation", missing_fact="Directory supervisor confirmation",
                          next_action="Verify the supervisor confirmation against this initiation and target"))
    claim_by_id = {x["claim_id"]: x for x in snapshot["claims"]}
    for issue in snapshot["issues"]:
        issue_id = issue["record_id"]
        if issue_id.startswith("claim-"):
            claim = next((x for x in snapshot["claims"]
                          if issue_id == f"claim-{x['claim_id']}-r{x['revision']}"), None)
            items = [x for x in queue if claim and x["subject_type"] == "claim"
                     and x["subject_id"] == claim["claim_id"] and x["revision"] == claim["revision"]]
            if items:
                for item in items:
                    item["issue_record_id"] = issue_id
                continue
        cancellation_item = next((x for x in queue if x["item_id"].startswith("cancellation:")
                                  and x["item_id"].endswith(":" + issue_id)), None)
        if cancellation_item:
            cancellation_item["issue_record_id"] = issue_id
            continue
        claim = claim_by_id.get(issue.get("claim_id")) or next(
            (x for key, x in claim_by_id.items() if key in issue_id.split("-")), None)
        owner = issue["owner"]
        if claim and owner == "Finance":
            owner = actors[claim["claim_id"]]["finance"]
        queue.append(dict(item_id=f"issue:{issue_id}", issue_record_id=issue_id, subject_type="claim" if claim else "issue",
                          subject_id=claim["claim_id"] if claim else issue_id,
                          revision=claim["revision"] if claim else None,
                          run_id=snapshot["run_id"], batch_id=snapshot["batch_id"],
                          source_ids=["registers"], expected_source_ids=["registers"],
                          reason=issue["reason"], missing_fact=issue["resolution_needed"],
                          owner=owner, next_action=issue["resolution_needed"], status="open"))
    if snapshot.get("operational_handoff") == "case-actions-v1":
        finance_holds = {(item["subject_id"], item["reason"]) for item in queue
                         if item["item_id"].startswith("issue:finance-")}
        queue = [item for item in queue if not (item["item_id"].endswith(":reason")
                 and (item["subject_id"], item["reason"]) in finance_holds)]
    if len({x["item_id"] for x in queue}) != len(queue):
        raise ValueError("Duplicate queue item identity")
    if not all(x["owner"] for x in queue):
        raise ValueError("Queue item has no owner")
    return queue


def _confirmed_responses(previous, snapshot, sheets):
    """Apply an admitted workbook confirmation to the exact prior queue item."""
    processes = {c["cancellation_id"]: c for c in snapshot["travel_cancellations"]}
    batch = int(snapshot["batch_id"].split("-")[1])
    if snapshot.get("operational_handoff") == "case-actions-v1":
        original = {}
        for row in sorted(sheets["Travel cancellations"], key=lambda r: r["Arrival batch"]):
            if row["Arrival batch"] <= batch:
                original.setdefault(row["Cancellation activity reference"], row)
        rows = [r for r in original.values() if r["Action"] == "confirmed"]
    else:
        rows = [r for r in sheets["Travel cancellations"]
                if r["Arrival batch"] == batch and r["Action"] == "confirmed"]
    result = []
    for item in previous:
        if "initiation_id" not in item:
            continue
        c = processes.get(item["cancellation_id"])
        if not c or c["status"] != "confirmed":
            continue
        for row in rows:
            event_id = row["Cancellation activity reference"]
            if event_id not in c["admitted_cancellation_event_ids"]:
                continue
            def matches(record, original):
                target = original["subject_type"].title()
                return (row["Cancellation reference"] == original["cancellation_id"]
                        and row["Initiation activity reference"] == original["initiation_id"]
                        and row["Acting employee or supervisor"] == original["owner"]
                        and row["Cancelled subject"] == original["subject_type"]
                        and row[f"{target} reference"] == original["subject_id"]
                        and row[f"{target} revision"] == original["revision"]
                        and record["event_id"] == event_id)
            evidence = dict(item_id=item["item_id"], subject_id=item["subject_id"], revision=item["revision"],
                            source_id="registers", event_id=event_id, verified=True)
            closed, = apply_evidence([item], evidence, validator=matches)
            result.append(dict(item_id=closed["item_id"], status=closed["status"], source_id="registers",
                               event_id=event_id, cancellation_id=c["cancellation_id"],
                               financial_status=c["financial_status"]))
            break
    return result


def seal_case_actions(snapshot, sheets, receipts, updates):
    """Select each next action at the business cutoff and retain the evidence behind it."""
    previous = snapshot.get("repair_cases", {})
    open_steps = [s for case in previous.values() for s in case["steps"] if s["status"] == "open"]
    responses = _confirmed_responses(open_steps, snapshot, sheets)
    cases, changes = advance_cases(snapshot, _queue(snapshot, sheets, receipts), previous, sheets,
                                  updates, receipts, {r["item_id"]: r for r in responses})
    snapshot["repair_cases"] = cases
    snapshot["repair_case_changes"] = changes
    issues = {issue["record_id"]: issue for issue in snapshot["issues"]}
    for claim in snapshot["claims"]:
        case = cases.get(f"claim:{claim['claim_id']}")
        if not case or case["status"] != "open":
            continue
        claim["assessment_reason"] = claim["reason"]
        action = case["next_action"]
        claim.update(next_owner=case["next_owner"], next_action=action, next_step_id=case["next_step_id"])
        if action != claim["reason"]:
            claim["reason"] = f"{claim['reason'].rstrip('.')}. {action}"
        issue = issues.get(f"claim-{claim['claim_id']}-r{claim['revision']}")
        if issue:
            issue.update(owner=case["next_owner"], resolution_needed=action)


def verify_case_actions(snapshot):
    """Check that every open case, claim and selected step agree at this cutoff."""
    cases = snapshot["repair_cases"]
    for key, case in cases.items():
        if key != case["case_id"] or (case["run_id"], case["batch_id"]) != (snapshot["run_id"], snapshot["batch_id"]):
            raise ValueError(f"Wrong repair case binding for {key}")
        active = {s["item_id"]: s for s in case["steps"] if s["status"] == "open"}
        for step in case["steps"]:
            history = step.get("transition_history", [])
            if (step["run_id"] != snapshot["run_id"] or not history
                    or any(event["run_id"] != snapshot["run_id"] for event in history)
                    or history[-1]["status_after"] != step["status"]
                    or not step["owner"] or not step["next_action"]
                    or (step["status"] != "open" and not history[-1].get("evidence"))):
                raise ValueError(f"Invalid repair step provenance for {step['item_id']}")
        if (len({s["item_id"] for s in case["steps"]}) != len(case["steps"])
                or len(active) != case["open_step_count"] or bool(active) != (case["status"] == "open")):
            raise ValueError(f"Invalid repair steps for {key}")
        selected = active.get(case["next_step_id"], {})
        if (active and not (selected.get("owner") and selected.get("next_action"))) or (
                selected.get("owner"), selected.get("next_action")) != (
                case["next_owner"], case["next_action"]):
            raise ValueError(f"Selected step differs from repair case {key}")
    for claim in snapshot["claims"]:
        cid = claim["claim_id"]
        case = cases.get(f"claim:{cid}", {})
        if claim["status"] == "held" and case.get("status") != "open":
            raise ValueError(f"Held claim {cid} has no open repair case")
        if case.get("status") != "open":
            continue
        if (case["revision"] != claim["revision"] or any(claim.get(k) != case[k]
                for k in ("next_step_id", "next_owner", "next_action"))
                or case["next_action"] not in claim["reason"]):
            raise ValueError(f"Claim and repair case disagree on the next action for {cid}")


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
