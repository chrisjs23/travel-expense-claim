"""Apply batch-1 observed decisions, Finance acceptances and cancellation requests."""

import argparse
import hashlib
import json
import re
from decimal import Decimal
from decimal import ROUND_HALF_UP
from pathlib import Path

from jsonschema import Draft202012Validator

from workbook import load_registers
from receipts import load_receipts
from pypdf import PdfReader


def cents(value):
    amount = Decimal(str(value)) * 100
    if amount != amount.to_integral_value() or amount <= 0:
        raise ValueError(f"Invalid positive EUR cents amount: {value}")
    return int(amount)


def batch_one(root, run_id, write=True):
    run = root / "artifacts/runs" / run_id
    intake_path = run / "batches/batch-1-intake.json"
    intake_bytes = intake_path.read_bytes()
    intake = json.loads(intake_bytes)
    source = json.loads((run / "sources.json").read_text())
    workbook_item = next(item for item in source["files"] if item["source_id"] == "registers")
    workbook_path = run / workbook_item["path"]
    if hashlib.sha256(workbook_path.read_bytes()).hexdigest() != workbook_item["sha256"]:
        raise ValueError("Workbook hash mismatch")
    sheets = load_registers(workbook_path)
    receipts_item = next(item for item in source["files"] if item["source_id"] == "receipts")
    receipts_path = run / receipts_item["path"]
    if hashlib.sha256(receipts_path.read_bytes()).hexdigest() != receipts_item["sha256"]:
        raise ValueError("Receipt binder hash mismatch")
    receipts = load_receipts(receipts_path)
    claims_item = next(item for item in source["files"] if item["source_id"] == "initial-claims")
    claim_pages = PdfReader(run / claims_item["path"]).pages
    people = {row["Employee ID"]: row for row in sheets["People"]}
    trips = {row["Trip reference"]: row for row in sheets["Trips"]}
    packets = {row["Decision reference"]: row for row in sheets["Review packets"]}
    claims = {claim["claim_id"]: claim for claim in intake["claims"]}
    issues = []
    def issue(record_id, reason, owner, needed):
        issues.append(dict(record_id=record_id, reason=reason, owner=owner,
                           resolution_needed=needed))

    merchant = {row["Expense reference"]: row for row in sheets["Merchant payments"]}
    for page in claim_pages:
        text = page.extract_text() or ""
        claim_id = re.search(r"^Claim reference:\s*(\S+)", text, re.MULTILINE).group(1)
        claim = claims[claim_id]
        trip = trips.get(claim["trip_id"])
        person = people.get(trip["Employee ID"]) if trip else None
        expected_ledger = {
            budget["Ledger reference"] for budget in sheets["Budget"]
            if person and budget["Department"] == person["Department"]
            and budget["Project"] == person["Project"]
            and str(budget["Budget period"]) == str(person["Budget period"])
        }
        original_lines = re.findall(
            r"^\d+\s+(COST-\S+)\s+(R-\S+)\s+(\d{4}-\d{2}-\d{2})\s+(\S+)\s+([A-Z]{3})$",
            text, re.MULTILINE)
        for line, (cost_id, receipt_id, _submitted, claimed, currency) in zip(claim["lines"], original_lines):
            receipt = receipts.get(cost_id)
            payment = merchant.get(cost_id)
            if not (trip and person and receipt and payment):
                line["reason"] = "Trip, directory, receipt or settled merchant proof missing"
                continue
            line["source_ids"] = ["initial-claims", "receipts", "registers"]
            matches = (receipt["receipt_id"] == receipt_id
                       and receipt["employee"] == trip["Employee ID"]
                       and receipt["trip"] == claim["trip_id"]
                       and receipt["currency"] == currency
                       and Decimal(receipt["gross_amount"]) == Decimal(claimed)
                       and payment["Employee ID"] == trip["Employee ID"]
                       and payment["Trip reference"] == claim["trip_id"]
                       and payment["Currency"] == currency
                       and Decimal(str(payment["Gross amount"])) == Decimal(claimed)
                       and payment["Receipt reference"] == receipt_id
                       and payment["Payment status"] == "settled")
            if not matches:
                line["reason"] = "Claim, receipt and settled merchant proof do not match"
                continue
            category = receipt["category"]
            if category == "personal":
                line.update(status="excluded", allowed_cents=0, reason="Personal purchase")
                continue
            if category not in ("transport", "conference", "lodging", "meals"):
                line["reason"] = f"Unknown category {category}; Finance disposition needed"
                continue
            allowed_original = Decimal(claimed)
            if category in ("lodging", "meals"):
                caps = [cap for cap in sheets["Caps"]
                        if cap["Destination"] == trip["Destination"]
                        and cap["Category"] == category and cap["Currency"] == currency
                        and cap["Effective from"].date() <= payment["Paid date"].date()
                        <= cap["Effective to"].date()]
                try:
                    units = int(receipt["documented_units"])
                except (ValueError, TypeError):
                    units = 0
                if len(caps) != 1 or units <= 0:
                    line["reason"] = "Applicable cap or positive documented units missing"
                    continue
                allowed_original = min(allowed_original,
                                       Decimal(str(caps[0]["Amount per unit"])) * units)
            rates = [rate for rate in sheets["FX"]
                     if rate["Currency"] == currency
                     and rate["Rate date"].date() == payment["Paid date"].date()]
            if len(rates) != 1:
                line["reason"] = "Exact Finance FX rate for employee payment date missing"
                continue
            allowed = int((allowed_original * Decimal(str(rates[0]["EUR per currency unit"]))
                           * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
            line.update(status="supported", allowed_cents=allowed,
                        reason="Receipt and settled merchant proof match; policy amount calculated")
        if all(line["allowed_cents"] is not None for line in claim["lines"]):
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
        role = row["Review roles"]
        role_columns = {"administration": "Administration reviewer",
                        "budget_owner": "Budget owner", "supervisor": "Supervisor",
                        "director": "Director"}
        roles = str(role).splitlines()
        valid = (person is not None and bool(roles)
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
        if not valid:
            issue(row["Decision reference"], "Decision actor, revision or packet mismatch",
                  "Travel Administration", "Verify current review authority and facts")
            continue
        claim["decision_ids"].append(row["Decision reference"])
        if row["Outcome"] == "return":
            claim.update(status="held", next_owner="Travel Administration",
                         reason=f"Returned by {role}: {row['Reason']}")
        elif row["Outcome"] == "reject":
            claim.update(status="rejected", next_owner=None,
                         reason=f"Rejected by {role}: {row['Reason']}")

    requests = []
    admitted = []
    claim_decisions = {}
    permit_approvals = {}
    for row in sheets["Review ledger"]:
        if row["Arrival batch"] == 1 and row["Subject type"] == "claim":
            claim_decisions[row["Decision reference"]] = row
        if row["Arrival batch"] == 1 and row["Subject type"] == "permit":
            trip = next((trip for trip in trips.values()
                         if trip["Permit reference"] == row["Subject reference"]), None)
            person = people.get(trip["Employee ID"]) if trip else None
            role_columns = {"administration": "Administration reviewer",
                            "budget_owner": "Budget owner", "supervisor": "Supervisor",
                            "director": "Director"}
            roles = str(row["Review roles"]).splitlines()
            if (trip and person and row["Outcome"] == "approve"
                    and int(row["Revision"]) == int(trip["Permit revision"])
                    and all(role in role_columns and row["Reviewer"] == person[role_columns[role]]
                            for role in roles)):
                permit_approvals.setdefault(row["Subject reference"], set()).update(roles)
    for row in sheets["Finance activity"]:
        if row["Arrival batch"] != 1:
            continue
        event_id = row["Activity reference"]
        claim = claims.get(row["Claim reference"])
        request_id = row["Request reference"]
        person = people.get(trips[claim["trip_id"]]["Employee ID"]) if claim and claim["trip_id"] in trips else None
        if (row["Activity type"] != "accepted" or claim is None or person is None
                or row["Finance officer"] != person["Finance officer"]
                or row["Payee ID"] != person["Payee ID"]
                or row["Currency"] != "EUR" or not request_id):
            issue(event_id, "Finance acceptance cannot be admitted",
                  "Finance", "Verify request, claim, payee, currency and officer")
            continue
        try:
            amount = cents(row["Obligation (EUR)"])
        except (ValueError, TypeError):
            issue(event_id, "Finance obligation is not positive integer EUR cents",
                  "Finance", "Correct the accepted obligation amount")
            continue
        admitted.append(event_id)
        requests.append(dict(request_id=request_id, claim_id=claim["claim_id"],
                             revision=claim["revision"], amount_cents=amount,
                             payee=row["Payee ID"], currency="EUR", status="accepted",
                             decision_ids=claim["decision_ids"].copy()))

    request_by_claim = {request["claim_id"]: request for request in requests}
    for claim in claims.values():
        if claim["status"] in ("withdrawn", "rejected", "held"):
            if claim["status"] in ("withdrawn", "rejected"):
                claim["allowed_cents"] = 0
                claim["balance_cents"] = 0
            continue
        if claim["allowed_cents"] is None:
            claim.update(status="held", next_owner="Travel Administration",
                         reason="Line evidence or monetary basis unresolved")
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
        trip = trips[claim["trip_id"]]
        if trip["International"]:
            permit_roles = {"administration", "budget_owner", "supervisor"}
            if Decimal(str(trip["Estimate (EUR)"])) > 1000:
                permit_roles.add("director")
            if not permit_roles <= permit_approvals.get(trip["Permit reference"], set()):
                claim.update(status="held", next_owner="Travel Administration",
                             reason="Required current permit approval missing")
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

    cancellations = []
    for row in sheets["Travel cancellations"]:
        if row["Arrival batch"] != 1:
            continue
        cancellation_id = row["Cancellation reference"]
        trip = trips.get(row["Trip reference"])
        person = people.get(trip["Employee ID"]) if trip else None
        valid = (row["Action"] == "requested" and trip is not None and person is not None
                 and row["Acting employee or supervisor"] == person["Employee ID"]
                 and int(row["Trip revision"]) == int(trip["Trip revision"])
                 and row["Permit reference"] == trip["Permit reference"])
        if not valid:
            issue(row["Cancellation activity reference"], "Cancellation initiation invalid",
                  "Travel Administration", "Verify initiator and exact trip/permit revision")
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
    for claim in claims.values():
        if claim["status"] == "held":
            issue(f"claim-{claim['claim_id']}-r{claim['revision']}", claim["reason"],
                  claim["next_owner"] or "Travel Administration",
                  "Supply or validate the missing evidence, authority or Finance status")
    snapshot = dict(intake)
    snapshot.update(batch_id="batch-1",
                    predecessor=dict(path="batch-1-intake.json",
                                     sha256=hashlib.sha256(intake_bytes).hexdigest()),
                    claims=list(claims.values()), requests=requests,
                    travel_cancellations=cancellations,
                    admitted_event_ids=admitted, issues=issues)
    Draft202012Validator(json.loads((root / "snapshot.schema.json").read_text())).validate(snapshot)
    output = run / "batches/batch-1.json"
    if write:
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
