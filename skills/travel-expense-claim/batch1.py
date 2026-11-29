"""Apply batch-1 observed decisions, Finance acceptances and cancellation requests."""

import argparse
import hashlib
import json
from decimal import Decimal, InvalidOperation
from pathlib import Path
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from jsonschema import Draft202012Validator

from payment_proposals import accept_proposal, prepare_proposals
from permit import apply_permit_review, permit_reviews
from event_history import deliveries
from review_context import record_decision_evidence, record_review_context
from budget import budget_review
from snapshot_chain import business_layout, check_prefix, intake_path as intake_file
from workbook import load_registers
from receipts import load_receipts
from eligibility import exception_record, review_line
from updates import read_updates
from event_rules import within_case_clock


def original_claim_lines(path):
    """Read the original line facts by claim and cost from the initial binder."""
    records = {}
    for claim in read_updates(path):
        claim_id = claim["claim_id"]
        costs = {line["cost_id"]: line for line in claim["lines"]}
        if claim_id in records or len(costs) != len(claim["lines"]):
            raise ValueError(f"Ambiguous original claim or costs for {claim_id}")
        records[claim_id] = dict(claim, employee=claim["employee_id"], lines=costs)
    return records


def cents(value):
    try:
        amount = Decimal(str(value)) * 100
    except InvalidOperation as exc:
        raise ValueError(f"Invalid EUR amount: {value}") from exc
    if not amount.is_finite() or amount != amount.to_integral_value() or amount <= 0:
        raise ValueError(f"Invalid positive EUR cents amount: {value}")
    return int(amount)


def batch_one(root, run_id, write=True):
    run = root / "artifacts/runs" / run_id
    source = json.loads((run / "sources.json").read_text())
    check_prefix(run, source, 0)
    intake_path = intake_file(run, source)
    intake_bytes = intake_path.read_bytes()
    intake = json.loads(intake_bytes)
    workbook_item = next(item for item in source["files"] if item["source_id"] == "registers")
    workbook_path = run / workbook_item["path"]
    if hashlib.sha256(workbook_path.read_bytes()).hexdigest() != workbook_item["sha256"]:
        raise ValueError("Workbook hash mismatch")
    sheets = load_registers(workbook_path)
    if intake.get("admission_rules") == "arrival-v1":
        from later_batches import process_arrival
        item = next(item for item in source["files"] if item["source_id"] == "initial-claims")
        originals = original_claim_lines(run / item["path"])
        intake["intake_workpaper"] = dict(path=intake_path.relative_to(run).as_posix(),
                                         sha256=hashlib.sha256(intake_bytes).hexdigest())
        return process_arrival(root, run, 1, intake, source, sheets, workbook_path, None, write, originals)
    receipts_item = next(item for item in source["files"] if item["source_id"] == "receipts")
    receipts_path = run / receipts_item["path"]
    if hashlib.sha256(receipts_path.read_bytes()).hexdigest() != receipts_item["sha256"]:
        raise ValueError("Receipt binder hash mismatch")
    receipts = load_receipts(receipts_path)
    claims_item = next(item for item in source["files"] if item["source_id"] == "initial-claims")
    people = {row["Employee ID"]: row for row in sheets["People"]}
    trips = {row["Trip reference"]: row for row in sheets["Trips"]}
    packets = {row["Decision reference"]: row for row in sheets["Review packets"]}
    claims = {claim["claim_id"]: claim for claim in intake["claims"]}
    strict_decisions = "http_last_modified" in workbook_item
    original_facts = original_claim_lines(run / claims_item["path"])
    issues = []
    def issue(record_id, reason, owner, needed, **links):
        item = dict(record_id=record_id, reason=reason, owner=owner,
                    resolution_needed=needed)
        item.update(links)
        if not any(old["record_id"] == record_id for old in issues):
            issues.append(item)

    cost_scoped = intake.get("line_eligibility") == "cost-scoped"
    reviews = permit_reviews(sheets, 1, source)
    merchant_costs = {row["Expense reference"] for row in sheets["Merchant payments"]}
    for claim_id, original in original_facts.items():
        claim = claims[claim_id]
        if strict_decisions:
            claim["submitted_date"] = original["submitted_date"].isoformat()
        trip = trips.get(claim["trip_id"])
        person = people.get(original["employee_id"])
        if (strict_decisions or cost_scoped) and (not trip or original["employee"] != trip["Employee ID"]):
            claim.update(status="held", next_owner="Travel Administration",
                         reason="Claimant identity differs from the employee on the linked trip")
            issue(claim_id, "Claimant identity differs from the employee on the linked trip",
                  "Travel Administration", "Verify claimant and trip identity", claim_id=claim_id)
        exception = original["finance_exception"] if cost_scoped else None
        unknown_cost = exception and exception["cost_id"] not in original["lines"]
        if unknown_cost:
            issue(f"exception-{claim_id}", "Finance exception references a cost outside the claim",
                  "Finance", "Verify the cost and claim revision", claim_id=claim_id)
        for line in claim["lines"]:
            facts = original["lines"][line["cost_id"]]
            cost_id = facts["cost_id"]
            receipt = receipts.get(cost_id)
            source_ids = ["initial-claims"]
            if receipt:
                source_ids.append("receipts")
            if cost_id in merchant_costs:
                source_ids.append("registers")
            line.update(review_line(facts, trip, person, receipt, sheets, source_ids, exception,
                                   claim=original if cost_scoped else None, permit=reviews.get(claim["trip_id"])))
            if line.get("exception_evidence"):
                claim["finance_exception"] = exception_record(exception, original["page_number"])
        if not unknown_cost and all(line["allowed_cents"] is not None for line in claim["lines"]):
            claim["allowed_cents"] = sum(line["allowed_cents"] for line in claim["lines"])
            claim["balance_cents"] = claim["allowed_cents"]

    for row in sheets["Review ledger"]:
        if row["Arrival batch"] != 1:
            continue
        if row["Subject type"] != "claim":
            continue
        claim = claims.get(row["Subject reference"])
        packet = packets.get(row["Decision reference"])
        if claim is None or packet is None:
            issue(row["Decision reference"], "Decision or packet lacks a current claim",
                  "Travel Administration", "Confirm subject and packet")
            continue
        trip = trips.get(claim["trip_id"])
        person = people.get(trip["Employee ID"]) if trip else None
        expected_ledger = {
            budget["Ledger reference"] for budget in sheets["Budget"]
            if person and budget["Department"] == person["Department"]
            and budget["Project"] == person["Project"]
            and str(budget["Budget period"]) == str(person["Budget period"])
        }
        role = row["Review roles"]
        role_columns = {"administration": "Administration reviewer",
                        "budget_owner": "Budget owner", "supervisor": "Supervisor",
                        "director": "Director"}
        roles = str(role).splitlines()
        packet_fields = ("Employee ID", "Trip reference", "Trip revision", "Business purpose", "Client",
                         "Schedule coverage", "Alternatives considered", "Permit reference", "Permit revision")
        packet_problem = None
        if strict_decisions and trip is not None:
            mismatched = [name for name in packet_fields if packet[name] != trip[name]]
            if packet.get("Reviewed estimate (EUR)") is not None:
                mismatched.append("permit-only Reviewed estimate (EUR)")
            if mismatched:
                packet_problem = "Review packet disagrees with current trip facts: " + ", ".join(mismatched)
        permitted_roles = (len(roles) == 1 or set(roles) == {"budget_owner", "supervisor"})
        valid = (person is not None and bool(roles) and permitted_roles
                 and all(part in role_columns and row["Reviewer"] == person[role_columns[part]]
                         for part in roles)
                 and int(row["Revision"]) == claim["revision"]
                 and packet["Trip reference"] == claim["trip_id"]
                 and int(packet["Trip revision"]) == claim["trip_revision"]
                 and packet["Employee ID"] == trip["Employee ID"]
                 and packet["Policy revision"] == source["source_version"]
                 and set(str(packet["Expense references"] or "").splitlines())
                 == {line["cost_id"] for line in claim["lines"]}
                 and set(str(packet["Budget record references"] or "").splitlines())
                 == expected_ledger)
        if strict_decisions:
            valid = (valid and packet_problem is None
                     and row["Outcome"] in ("approve", "return", "reject")
                     and (row["Outcome"] == "approve" or bool(str(row["Reason"] or "").strip())))
        if strict_decisions:
            when = row["Decision time (UTC)"]
            if isinstance(when, datetime):
                when = when.replace(tzinfo=timezone.utc).astimezone(
                    ZoneInfo(source["case_clock"]["timezone"])).date()
                valid = (valid and original_facts[claim["claim_id"]]["submitted_date"] <= when
                         <= date.fromisoformat(source["case_clock"]["date"]))
            else:
                valid = False
            revisions = set(str(row["Source revisions"] or "").splitlines())
            valid = (valid and source["source_version"] in revisions
                     and (workbook_item.get("version") or workbook_item.get("business_version")) in revisions)
            acceptance_times = [event["Activity time (UTC)"] for event in sheets["Finance activity"]
                                if event["Activity type"] == "accepted"
                                and event["Claim reference"] == claim["claim_id"]
                                and isinstance(event["Activity time (UTC)"], datetime)]
            if acceptance_times:
                decision_time = row["Decision time (UTC)"].replace(tzinfo=timezone.utc)
                first_acceptance = min(t.replace(tzinfo=timezone.utc) for t in acceptance_times)
                valid = valid and decision_time < first_acceptance
        if not valid:
            issue(row["Decision reference"], packet_problem or
                  "Decision actor, role, revision, source, outcome or packet mismatch",
                  "Travel Administration", "Verify current review authority and facts",
                  claim_id=claim["claim_id"])
            continue
        claim["decision_ids"].append(row["Decision reference"])
        if strict_decisions:
            record_decision_evidence(claim, row)
        if row["Outcome"] == "return":
            claim.update(status="held", next_owner="Travel Administration",
                         reason=f"Returned by {role}: {row['Reason']}")
        elif row["Outcome"] == "reject":
            claim.update(status="rejected", next_owner=None,
                         reason=f"Rejected by {role}: {row['Reason']}")

    requests = []
    admitted = []
    claim_decisions = {}
    for trip_id, review in reviews.items():
        if not review.get("invalid_decision_ids"):
            continue
        for claim in claims.values():
            if claim["trip_id"] == trip_id:
                issue(f"permit-review-{review['permit_id']}-{claim['claim_id']}",
                      "Invalid permit decision records: " + ", ".join(review["invalid_decision_ids"]),
                      "Travel Administration", "Verify permit reviewers, packet identity and source revisions for "
                      + ", ".join(review["invalid_decision_ids"]),
                      claim_id=claim["claim_id"], permit_id=review["permit_id"])
    for row in sheets["Review ledger"]:
        if row["Arrival batch"] == 1 and row["Subject type"] == "claim":
            claim_decisions[row["Decision reference"]] = row
    finance = list(deliveries(sheets["Finance activity"], "Activity reference", 1))
    # Reproduce sealed runs written before local proposals were retained.
    for row, conflict in (finance if "payment_proposals" not in intake else []):
        event_id = row["Activity reference"]
        if conflict:
            issue(event_id, "Conflicting Finance event payload", "Finance",
                  "Resolve the immutable event conflict", claim_id=conflict["Claim reference"],
                  request_id=conflict["Request reference"])
            continue
        claim = claims.get(row["Claim reference"])
        request_id = row["Request reference"]
        person = people.get(trips[claim["trip_id"]]["Employee ID"]) if claim and claim["trip_id"] in trips else None
        if (row["Activity type"] != "accepted" or claim is None or person is None
                or row["Finance officer"] != person["Finance officer"]
                or row["Payee ID"] != person["Payee ID"]
                or row["Currency"] != "EUR" or not row["Activity time (UTC)"] or not request_id
                or any(r["request_id"] == request_id or r["claim_id"] == claim["claim_id"] for r in requests)):
            issue(event_id, "Finance acceptance cannot be admitted",
                  "Finance", "Verify request, claim, payee, currency and officer",
                  **({"claim_id": claim["claim_id"], "request_id": request_id} if claim else {}))
            continue
        try:
            amount = cents(row["Obligation (EUR)"])
        except (ValueError, TypeError):
            issue(event_id, "Finance obligation is not positive integer EUR cents",
                  "Finance", "Correct the accepted obligation amount",
                  claim_id=claim["claim_id"], request_id=request_id)
            continue
        admitted.append(event_id)
        requests.append(dict(request_id=request_id, claim_id=claim["claim_id"],
                             revision=claim["revision"], amount_cents=amount,
                             payee=row["Payee ID"], currency="EUR", status="accepted",
                             decision_ids=claim["decision_ids"].copy()))

    request_by_claim = {request["claim_id"]: request for request in requests}
    for claim in claims.values():
        conflict = next((item for item in issues if item.get("claim_id") == claim["claim_id"]), None)
        if conflict:
            claim.update(status="held", next_owner=conflict["owner"], reason=conflict["reason"])
            continue
        if claim["status"] in ("withdrawn", "rejected", "held"):
            if claim["status"] in ("withdrawn", "rejected"):
                claim["allowed_cents"] = 0
                claim["balance_cents"] = 0
            continue
        if claim["allowed_cents"] is None:
            claim.update(status="held", next_owner="Travel Administration",
                         reason="Line evidence or monetary basis unresolved")
            continue
        if claim["allowed_cents"] == 0 and claim["claim_id"] not in request_by_claim:
            claim.update(status="closed-no-payment", next_owner=None,
                         reason="Zero entitlement after line review; no reimbursement due")
            continue
        approved_roles = set()
        for decision_id in claim["decision_ids"]:
            row = claim_decisions[decision_id]
            if row["Outcome"] == "approve":
                approved_roles.update(str(row["Review roles"]).splitlines())
        required = {"administration", "budget_owner", "supervisor"}
        if claim["allowed_cents"] > 100000:
            required.add("director")
        if not required <= approved_roles:
            claim.update(status="held", next_owner="Travel Administration",
                         reason="Required current claim approval missing")
            continue
        request = request_by_claim.get(claim["claim_id"])
        if request and request["amount_cents"] != claim["allowed_cents"]:
            claim.update(status="held", next_owner="Finance",
                         reason="Accepted obligation differs from supported claim amount")
            issue(request["request_id"], "Accepted amount differs from calculated entitlement",
                  "Finance", "Confirm accepted obligation or corrected claim basis")
            continue
        claim.update(status="ready", next_owner="Finance" if request else "Travel Administration",
                     reason="Supported amount and observed claim approvals align; "
                            + ("Finance accepted request" if request else "payment request not accepted"))

    for claim in claims.values():
        apply_permit_review(claim, reviews)

    cancellations = []
    for row, conflict in deliveries(sheets["Travel cancellations"], "Cancellation activity reference", 1):
        event_id = row["Cancellation activity reference"]
        if conflict:
            issue(event_id, "Conflicting cancellation event payload", "Travel Administration",
                  "Resolve the immutable cancellation event conflict", cancellation_id=conflict["Cancellation reference"])
            continue
        cancellation_id = row["Cancellation reference"]
        trip = trips.get(row["Trip reference"])
        person = people.get(trip["Employee ID"]) if trip else None
        valid = (row["Action"] == "requested" and trip is not None and person is not None
                 and row["Acting employee or supervisor"] == person["Employee ID"]
                 and int(row["Trip revision"]) == int(trip["Trip revision"])
                 and row["Permit reference"] == trip["Permit reference"])
        if strict_decisions:
            valid = (valid and within_case_clock(row["Activity time (UTC)"], source)
                     and row["Permit revision"] == trip["Permit revision"]
                     and row["Cancelled subject"] in ("trip", "permit")
                     and (row["Cancelled subject"] != "permit" or bool(trip["Permit reference"]))
                     and row["Initiation activity reference"] is None
                     and row["Effective time (UTC)"] is None)
        if not valid:
            issue(event_id, "Cancellation initiation invalid",
                  "Travel Administration", "Verify initiator and exact trip/permit revision",
                  cancellation_id=cancellation_id)
            continue
        affected = [claim["claim_id"] for claim in claims.values()
                    if claim["trip_id"] == row["Trip reference"]]
        original = [request["request_id"] for request in requests
                    if request["claim_id"] in affected]
        financial_unresolved = bool(affected or original or trip["First commitment date"])
        financial_issue_id = f"cancellation-{cancellation_id}-costs" if financial_unresolved else None
        if financial_issue_id:
            issue(financial_issue_id, "Cancellation has an affected cost or commitment",
                  "Finance", "Provide cost disposition after supervisor confirmation")
        cancellations.append(dict(cancellation_id=cancellation_id,
                                  target_type=row["Cancelled subject"],
                                  trip_id=row["Trip reference"],
                                  trip_revision=int(row["Trip revision"]),
                                  permit_id=row["Permit reference"],
                                  permit_revision=int(row["Permit revision"]) if row["Permit revision"] is not None else None,
                                  status="requested",
                                  admitted_cancellation_event_ids=[row["Cancellation activity reference"]],
                                  requested_at=row["Activity time (UTC)"].isoformat() + "Z",
                                  confirmed_at=None, effective_at=None,
                                  affected_claim_ids=affected, original_request_ids=original,
                                  financial_status="unresolved" if financial_unresolved else "no-financial-effect",
                                  next_owner=person["Supervisor"],
                                  reason="Employee requested cancellation; supervisor confirmation pending",
                                  issue_record_ids=[financial_issue_id] if financial_issue_id else []))
        for claim_id in affected:
            if claims[claim_id]["status"] in ("pending", "ready"):
                claims[claim_id].update(status="held", next_owner=person["Supervisor"],
                                        reason=f"Cancellation {cancellation_id} requested; confirmation pending")
    if "payment_proposals" in intake:
        prepare_proposals(dict(intake, claims=list(claims.values()), requests=requests, issues=issues,
                               permit_reviews=reviews, travel_cancellations=cancellations,
                               intake_workpaper=business_layout(source)), sheets, "batch-1")
        for row, conflict in finance:
            event_id = row["Activity reference"]
            record = conflict or row
            claim = claims.get(record["Claim reference"])
            trip = trips.get(claim["trip_id"]) if claim else None
            person = people.get(trip["Employee ID"]) if trip else None
            timely = not strict_decisions or within_case_clock(row["Activity time (UTC)"], source)
            request = None if conflict or not timely else accept_proposal(intake["payment_proposals"], row, person)
            if request:
                requests.append(request)
                admitted.append(event_id)
                claim.update(next_owner="Finance", reason="Finance accepted the locally prepared payment request")
            else:
                reason = "Conflicting Finance event payload" if conflict else "Finance acceptance has no matching local proposal"
                issue(event_id, reason, "Finance", "Reconcile the event with the reviewed local obligation",
                      claim_id=record["Claim reference"], request_id=record["Request reference"])
                if claim:
                    claim.update(status="held", next_owner="Finance", reason=reason)
    for claim in claims.values():
        if claim["status"] == "held":
            issue(f"claim-{claim['claim_id']}-r{claim['revision']}", claim["reason"],
                  claim["next_owner"] or "Travel Administration",
                  "Supply or validate the missing evidence, authority or Finance status")
    snapshot = dict(intake)
    snapshot.update(batch_id="batch-1", permit_reviews=reviews,
                    predecessor=None if business_layout(source) else dict(path="batch-1-intake.json",
                                     sha256=hashlib.sha256(intake_bytes).hexdigest()),
                    claims=list(claims.values()), requests=requests,
                    travel_cancellations=cancellations,
                    admitted_event_ids=admitted, issues=issues)
    if business_layout(source):
        snapshot["intake_workpaper"] = dict(path="workpapers/batch-1-intake.json",
                                           sha256=hashlib.sha256(intake_bytes).hexdigest())
    record_review_context(snapshot, sheets)
    snapshot["budget_review"] = budget_review(snapshot, sheets)
    Draft202012Validator(json.loads((root / "snapshot.schema.json").read_text())).validate(snapshot)
    output = run / "batches/batch-1.json"
    if write:
        output.parent.mkdir(exist_ok=True)
        with output.open("xb") as file:
            file.write((json.dumps(snapshot, indent=2, ensure_ascii=False) + "\n").encode())
    return output, snapshot


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    parser.add_argument("--root", type=Path, default=Path("."))
    args = parser.parse_args()
    output, snapshot = batch_one(args.root, args.run_id)
    print(f"Sealed {output} with {len(snapshot['requests'])} accepted requests, "
          f"{len(snapshot['admitted_event_ids'])} Finance events and "
          f"{len(snapshot['travel_cancellations'])} cancellation requests")
