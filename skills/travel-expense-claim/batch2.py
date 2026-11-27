"""Reconcile the observed second arrival batch against the sealed first batch."""

import argparse
import hashlib
import json
from copy import deepcopy
from pathlib import Path

from jsonschema import Draft202012Validator

from batch1 import cents
from event_history import deliveries
from review_context import record_review_context
from budget import budget_review
from workbook import load_registers


def _utc(value):
    return value.isoformat() + "Z"


def batch_two(root, run_id, write=True):
    run = root / "artifacts/runs" / run_id
    prior_path = run / "batches/batch-1.json"
    prior_bytes = prior_path.read_bytes()
    snapshot = deepcopy(json.loads(prior_bytes))
    source = json.loads((run / "sources.json").read_text())
    workbook_item = next(item for item in source["files"] if item["source_id"] == "registers")
    workbook_path = run / workbook_item["path"]
    if hashlib.sha256(workbook_path.read_bytes()).hexdigest() != workbook_item["sha256"]:
        raise ValueError("Workbook hash mismatch")
    sheets = load_registers(workbook_path)
    claims = {claim["claim_id"]: claim for claim in snapshot["claims"]}
    requests = {request["request_id"]: request for request in snapshot["requests"]}
    trips = {row["Trip reference"]: row for row in sheets["Trips"]}
    people = {row["Employee ID"]: row for row in sheets["People"]}
    cancellations = {item["cancellation_id"]: item for item in snapshot["travel_cancellations"]}
    issues = {item["record_id"]: item for item in snapshot["issues"]}
    seen_finance = set(snapshot["admitted_event_ids"])
    seen_cancellation = {event for item in cancellations.values()
                         for event in item["admitted_cancellation_event_ids"]}

    def issue(record_id, reason, owner, needed, **links):
        item = dict(record_id=record_id, reason=reason, owner=owner,
                    resolution_needed=needed)
        item.update(links)
        issues[record_id] = item

    # The workbook contains future arrivals; only batch 2 is visible here.
    for row, conflict in deliveries(sheets["Finance activity"], "Activity reference", 2):
        event_id = row["Activity reference"]
        if conflict:
            issue(event_id, "Conflicting Finance event payload", "Finance",
                  "Resolve the immutable event conflict", claim_id=conflict["Claim reference"],
                  request_id=conflict["Request reference"])
            continue
        request = requests.get(row["Request reference"])
        claim = claims.get(row["Claim reference"])
        trip = trips.get(claim["trip_id"]) if claim else None
        person = people.get(trip["Employee ID"]) if trip else None
        event_type = row["Activity type"]
        valid = (event_id not in seen_finance and request is not None and claim is not None
                 and request["claim_id"] == claim["claim_id"]
                 and request["revision"] == claim["revision"]
                 and person is not None and row["Finance officer"] == person["Finance officer"]
                 and row["Payee ID"] == request["payee"] == person["Payee ID"]
                 and row["Currency"] == request["currency"] == "EUR"
                 and row["Activity time (UTC)"] is not None
                 and event_type in ("settled", "failed", "cancellation_requested"))
        if not valid:
            issue(event_id, "Finance event cannot be admitted", "Finance",
                  "Verify event identity, request, claim, payee, currency, officer and time",
                  **({"claim_id": claim["claim_id"], "request_id": row["Request reference"]}
                     if claim else {"request_id": row["Request reference"]}))
            continue
        if event_type == "settled":
            try:
                amount = cents(row["Amount (EUR)"])
            except (ValueError, TypeError):
                issue(event_id, "Settlement amount invalid", "Finance",
                      "Provide a positive integer EUR cents transfer amount",
                      claim_id=claim["claim_id"], request_id=request["request_id"])
                continue
            claim["paid_cents"] += amount
            request["status"] = "settled"
        elif row["Amount (EUR)"] is not None:
            issue(event_id, "Nonpayment event has an amount", "Finance",
                  "Confirm the event type and actual transfer",
                  claim_id=claim["claim_id"], request_id=request["request_id"])
            continue
        elif event_type == "failed":
            request["status"] = "held"
            claim.update(status="held", next_owner="Finance",
                         reason="Finance payment attempt failed; new attempt needs Finance authorization")
            issue(f"finance-{event_id}", "Payment attempt failed", "Finance",
                  "Confirm status and authorize a new attempt or disposition")
        else:
            request["status"] = "cancel-pending"
            claim.update(status="held", next_owner="Finance",
                         reason="Finance cancellation requested; confirmation or status pending")
            issue(f"finance-{event_id}", "Finance cancellation is pending", "Finance",
                  "Confirm cancellation or actual payment status before replacement or closure")
        seen_finance.add(event_id)
        snapshot["admitted_event_ids"].append(event_id)

    for row, conflict in deliveries(sheets["Travel cancellations"], "Cancellation activity reference", 2):
        event_id = row["Cancellation activity reference"]
        if conflict:
            issue(event_id, "Conflicting cancellation event payload", "Travel Administration",
                  "Resolve the immutable cancellation event conflict", cancellation_id=conflict["Cancellation reference"])
            continue
        cancellation_id = row["Cancellation reference"]
        trip = trips.get(row["Trip reference"])
        person = people.get(trip["Employee ID"]) if trip else None
        prior = cancellations.get(cancellation_id)
        matching = (event_id not in seen_cancellation and trip is not None and person is not None
                    and row["Trip revision"] == trip["Trip revision"]
                    and row["Permit reference"] == trip["Permit reference"]
                    and row["Permit revision"] == trip["Permit revision"]
                    and row["Activity time (UTC)"] is not None)
        if row["Action"] == "requested":
            if not matching or prior is not None or row["Acting employee or supervisor"] != person["Employee ID"]:
                issue(event_id, "Cancellation initiation invalid", "Travel Administration",
                      "Verify employee, subject and current trip/permit revision",
                      cancellation_id=cancellation_id)
                continue
            affected = [claim["claim_id"] for claim in snapshot["claims"] if claim["trip_id"] == row["Trip reference"]]
            originals = [request["request_id"] for request in snapshot["requests"] if request["claim_id"] in affected]
            unresolved = bool(affected or originals or trip["First commitment date"])
            issue_id = f"cancellation-{cancellation_id}-costs" if unresolved else None
            if issue_id:
                issue(issue_id, "Cancellation has an affected cost or commitment", "Finance",
                      "Provide cost and accepted-request disposition after supervisor confirmation")
            prior = dict(cancellation_id=cancellation_id, target_type=row["Cancelled subject"],
                         trip_id=row["Trip reference"], trip_revision=int(row["Trip revision"]),
                         permit_id=row["Permit reference"],
                         permit_revision=int(row["Permit revision"]) if row["Permit revision"] is not None else None,
                         status="requested", admitted_cancellation_event_ids=[event_id],
                         requested_at=_utc(row["Activity time (UTC)"]), confirmed_at=None,
                         effective_at=None, affected_claim_ids=affected, original_request_ids=originals,
                         financial_status="unresolved" if unresolved else "no-financial-effect",
                         next_owner=person["Supervisor"], reason="Employee requested cancellation; supervisor confirmation pending",
                         issue_record_ids=[issue_id] if issue_id else [])
            cancellations[cancellation_id] = prior
            snapshot["travel_cancellations"].append(prior)
            for claim_id in affected:
                claims[claim_id].update(status="held", next_owner=person["Supervisor"],
                                        reason=f"Cancellation {cancellation_id} requested; confirmation pending")
        elif row["Action"] == "confirmed":
            if (not matching or prior is None or prior["status"] != "requested"
                    or prior["target_type"] != row["Cancelled subject"]
                    or prior["trip_id"] != row["Trip reference"]
                    or prior["trip_revision"] != int(row["Trip revision"])
                    or prior["permit_id"] != row["Permit reference"]
                    or prior["permit_revision"] != (int(row["Permit revision"]) if row["Permit revision"] is not None else None)
                    or row["Initiation activity reference"] != prior["admitted_cancellation_event_ids"][0]
                    or row["Acting employee or supervisor"] != person["Supervisor"]
                    or _utc(row["Activity time (UTC)"]) <= prior["requested_at"]
                    or row["Effective time (UTC)"] is None):
                issue(event_id, "Cancellation confirmation invalid", "Travel Administration",
                      "Verify supervisor, initiation, subject, revision and timing")
                continue
            prior.update(status="confirmed", confirmed_at=_utc(row["Activity time (UTC)"]),
                         effective_at=_utc(row["Effective time (UTC)"]),
                         next_owner="Finance" if prior["financial_status"] == "unresolved" else None,
                         reason="Supervisor confirmed; Finance disposition pending" if prior["financial_status"] == "unresolved"
                                else "Supervisor confirmed; no financial effect observed")
            prior["admitted_cancellation_event_ids"].append(event_id)
            for claim_id in prior["affected_claim_ids"]:
                claims[claim_id].update(status="held", next_owner="Finance",
                                        reason=f"Cancellation {cancellation_id} confirmed; financial disposition pending")
        else:
            issue(event_id, "Unknown cancellation action", "Travel Administration",
                  "Confirm cancellation action", cancellation_id=cancellation_id)
            continue
        seen_cancellation.add(event_id)

    for claim in snapshot["claims"]:
        if claim["allowed_cents"] is not None:
            claim["balance_cents"] = claim["allowed_cents"] - claim["paid_cents"]
        request_ids = {item["request_id"] for item in snapshot["requests"]
                       if item["claim_id"] == claim["claim_id"]}
        cancellation_ids = {item["cancellation_id"] for item in snapshot["travel_cancellations"]
                            if claim["claim_id"] in item["affected_claim_ids"]}
        linked_event_issue = next((item for item in issues.values()
                                   if item.get("claim_id") == claim["claim_id"]
                                   or item.get("request_id") in request_ids
                                   or item.get("cancellation_id") in cancellation_ids), None)
        if linked_event_issue:
            claim.update(status="held", next_owner=linked_event_issue["owner"],
                         reason=linked_event_issue["reason"])
            issue(f"claim-{claim['claim_id']}-r{claim['revision']}", claim["reason"],
                  claim["next_owner"], "Resolve the linked event issue before closure")
            continue
        if claim["paid_cents"] and claim["allowed_cents"] is None:
            issue(f"finance-{claim['claim_id']}-unknown-entitlement",
                  "Confirmed payment has no supported entitlement yet", "Finance",
                  "Reconcile actual transfer after Travel Administration establishes entitlement")
        if claim["balance_cents"] is not None and claim["balance_cents"] < 0:
            claim.update(status="held", next_owner="Finance",
                         reason="Confirmed payment exceeds current supported obligation")
            issue(f"finance-{claim['claim_id']}-overpayment",
                  "Confirmed payment exceeds current supported obligation", "Finance",
                  "Confirm overpayment resolution or authorized adjustment")
        elif (claim["status"] == "ready" and claim["paid_cents"]
              and claim["balance_cents"] > 0):
            claim.update(status="pending", next_owner="Finance",
                         reason="Partial confirmed settlement; remaining balance awaits Finance")
            for request in snapshot["requests"]:
                if request["claim_id"] == claim["claim_id"]:
                    request["status"] = "accepted"
        if (claim["status"] == "ready" and claim["allowed_cents"] is not None
                and claim["paid_cents"] == claim["allowed_cents"]
                and not any(item["claim_id"] == claim["claim_id"] and item["status"] != "settled"
                            for item in snapshot["requests"])
                and not any(claim["claim_id"] in item["affected_claim_ids"]
                            and item["financial_status"] == "unresolved"
                            for item in snapshot["travel_cancellations"])):
            claim.update(status="closed-reimbursed", next_owner=None,
                         reason="Current entitlement and approvals supported; confirmed net paid equals obligation")
        if claim["status"] == "held":
            issue(f"claim-{claim['claim_id']}-r{claim['revision']}", claim["reason"],
                  claim["next_owner"] or "Travel Administration",
                  "Supply or validate the missing evidence, authority or Finance status")

    snapshot.update(batch_id="batch-2", predecessor=dict(path="batch-1.json",
                    sha256=hashlib.sha256(prior_bytes).hexdigest()), issues=list(issues.values()))
    record_review_context(snapshot, sheets)
    snapshot["budget_review"] = budget_review(snapshot, sheets)
    Draft202012Validator(json.loads((root / "snapshot.schema.json").read_text())).validate(snapshot)
    output = run / "batches/batch-2.json"
    if write:
        with output.open("xb") as file:
            file.write((json.dumps(snapshot, indent=2, ensure_ascii=False) + "\n").encode())
    return output, snapshot


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    parser.add_argument("--root", type=Path, default=Path("."))
    args = parser.parse_args()
    path, state = batch_two(args.root, args.run_id)
    print(f"Sealed {path}: {sum(c['status'] == 'closed-reimbursed' for c in state['claims'])} reimbursed claims; "
          f"{len(state['admitted_event_ids'])} admitted Finance events")
