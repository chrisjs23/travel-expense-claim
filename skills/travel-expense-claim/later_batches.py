"""Apply retained claim revisions, human decisions and Finance/cancellation batches 3–4."""

import argparse
import hashlib
import json
from copy import deepcopy
from datetime import date
from decimal import Decimal
from pathlib import Path

from jsonschema import Draft202012Validator

from batch1 import cents
from receipts import load_receipts
from updates import read_updates
from permit import apply_permit_review, permit_reviews
from event_history import deliveries
from review_context import record_review_context
from budget import budget_review
from workbook import load_registers
from eligibility import review_line


ROLES = {"administration": "Administration reviewer", "budget_owner": "Budget owner",
         "supervisor": "Supervisor", "director": "Director"}


def _iso(value):
    return value.isoformat() + "Z"


def _read_bound(run, source, source_id):
    item = next(x for x in source["files"] if x["source_id"] == source_id)
    path = run / item["path"]
    if hashlib.sha256(path.read_bytes()).hexdigest() != item["sha256"]:
        raise ValueError(f"{source_id} hash mismatch")
    return path


def _net_by_request(transfers, refunded):
    totals = {}
    for event_id, (request_id, amount) in transfers.items():
        totals[request_id] = totals.get(request_id, 0) + amount - refunded.get(event_id, 0)
    return totals


def _line(update, line, trip, person, sheets, receipts, claims, requests):
    cost_id = line["cost_id"]
    finding = dict(cost_id=cost_id, source_ids=["claim-updates", "receipts", "registers"],
                   status="unresolved", allowed_cents=None,
                   first_submitted_date=line["first_submitted_date"].isoformat(),
                   reason="Evidence or policy amount unresolved")
    related = update["related_earlier_claims"]
    for claim_id in related:
        earlier = claims.get(claim_id)
        if not earlier or earlier["trip_id"] != trip["Trip reference"]:
            continue
        supported = any(old["cost_id"] == cost_id and (old["allowed_cents"] or 0) > 0
                        for old in earlier["lines"])
        for request in requests:
            if (supported and request["claim_id"] == claim_id
                    and request["revision"] == earlier["revision"]
                    and (request["status"] != "cancelled" or request.get("net_paid_cents", 0) > 0)):
                finding.update(status="excluded", allowed_cents=0, prior_request_id=request["request_id"],
                               reason=f"Prior cost obligation retained under {claim_id}; no duplicate reimbursement")
                return finding
    receipt = receipts.get(cost_id)
    payment = next((x for x in sheets["Merchant payments"] if x["Expense reference"] == cost_id), None)
    return review_line(line, trip, person, receipt, payment, sheets, finding["source_ids"],
                       update["finance_exception"])


def apply_batch(root, run_id, batch_number, write=True):
    if batch_number not in (3, 4):
        raise ValueError("Only supplied later batches 3 and 4 are supported")
    run = root / "artifacts/runs" / run_id
    prior_path = run / "batches" / f"batch-{batch_number - 1}.json"
    prior_bytes = prior_path.read_bytes()
    snapshot = deepcopy(json.loads(prior_bytes))
    source = json.loads((run / "sources.json").read_text())
    sheets = load_registers(_read_bound(run, source, "registers"))
    receipts = load_receipts(_read_bound(run, source, "receipts"))
    updates = read_updates(_read_bound(run, source, "claim-updates"))
    claims = {x["claim_id"]: x for x in snapshot["claims"]}
    requests = {x["request_id"]: x for x in snapshot["requests"]}
    cancellations = {x["cancellation_id"]: x for x in snapshot["travel_cancellations"]}
    issues = {x["record_id"]: x for x in snapshot["issues"]}
    trips = {x["Trip reference"]: x for x in sheets["Trips"]}
    people = {x["Employee ID"]: x for x in sheets["People"]}
    packets = {x["Decision reference"]: x for x in sheets["Review packets"]}

    def issue(key, reason, owner, needed, **links):
        issues[key] = dict(record_id=key, reason=reason, owner=owner, resolution_needed=needed, **links)

    # Finance event identity is global across batches. Keep a transfer ledger
    # from admitted source rows so refunds can name and cap the original transfer.
    earlier_finance = {}
    transfers = {}
    refunded = {}
    for row in sorted(sheets["Finance activity"], key=lambda item: item["Arrival batch"]):
        event_id = row["Activity reference"]
        if row["Arrival batch"] < batch_number and event_id not in earlier_finance:
            earlier_finance[event_id] = row
            if event_id in snapshot["admitted_event_ids"] and row["Activity type"] == "settled":
                transfers[event_id] = (row["Request reference"], cents(row["Amount (EUR)"]))
            if event_id in snapshot["admitted_event_ids"] and row["Activity type"] == "refund":
                original = row["Original activity reference"]
                refunded[original] = refunded.get(original, 0) + cents(row["Amount (EUR)"])
    paid_by_request = _net_by_request(transfers, refunded)
    prior_obligations = [dict(r, net_paid_cents=paid_by_request.get(r["request_id"], 0))
                         for r in snapshot["requests"]]

    for update in updates:
        if update["arrival_batch"] != batch_number:
            continue
        claim_id = update["claim_id"]
        old = claims.get(claim_id)
        trip = trips.get(update["trip_id"])
        person = people.get(update["employee_id"])
        if (not trip or not person or trip["Employee ID"] != update["employee_id"]
                or update["trip_revision"] != int(trip["Trip revision"])
                or update["status"] not in ("submitted", "withdrawn")
                or update["revision"] != (old["revision"] + 1 if old else 1)
                or (old and people[trips[old["trip_id"]]["Employee ID"]]["Employee ID"] != update["employee_id"])):
            issue(f"update-{claim_id}-r{update['revision']}", "Claim update identity or revision invalid",
                  "Travel Administration", "Verify source claim, employee and trip revision")
            continue
        exception = update["finance_exception"]
        if exception and (exception["authorizing_officer"] != person["Finance officer"]
                          or exception["claim_id"] != claim_id or exception["revision"] != update["revision"]
                          or exception["cost_id"] not in {line["cost_id"] for line in update["lines"]}
                          or exception["allowed_original_amount"] is None
                          or exception["allowed_original_amount"] < 0):
            issue(f"update-{claim_id}-r{update['revision']}", "Finance exception identity invalid",
                  "Finance", "Verify officer, claim/revision, cost and allowed amount")
            continue
        if old:
            prior_dates = {x["cost_id"]: x["first_submitted_date"] for x in old["lines"]
                           if "first_submitted_date" in x}
            for line in update["lines"]:
                if line["cost_id"] in prior_dates:
                    line["first_submitted_date"] = date.fromisoformat(prior_dates[line["cost_id"]])
        lines = [_line(update, line, trip, person, sheets, receipts, claims, prior_obligations) for line in update["lines"]]
        allowed = sum(x["allowed_cents"] for x in lines) if all(x["allowed_cents"] is not None for x in lines) else None
        for key in list(issues):
            if key.startswith(f"claim-{claim_id}-r"):
                del issues[key]
        claim = dict(claim_id=claim_id, revision=update["revision"], trip_id=update["trip_id"],
                     trip_revision=update["trip_revision"], status="held", lines=lines,
                     allowed_cents=allowed, paid_cents=old["paid_cents"] if old else 0,
                     balance_cents=(allowed - old["paid_cents"] if allowed is not None and old else allowed),
                     decision_ids=[], next_owner="Travel Administration",
                     reason="Material revision requires current evidence and reviews",
                     update_source=dict(source_id="claim-updates", page=update["page_number"]),
                     superseded_decision_ids=old["decision_ids"] if old else [])
        if update["status"] == "withdrawn":
            claim.update(status="withdrawn", next_owner="Finance" if claim["paid_cents"] else None,
                         reason="Withdrawn revision; prior transfers retained for Finance reconciliation"
                                if claim["paid_cents"] else "Withdrawn before reimbursement")
            if claim["paid_cents"]:
                issue(f"finance-{claim_id}-withdrawal", "Withdrawal retains confirmed payment",
                      "Finance", "Provide disposition of prior confirmed transfer")
        if exception:
            claim["finance_exception"] = dict(officer=exception["authorizing_officer"],
                                              cost_id=exception["cost_id"],
                                              allowed_original_cents=int(exception["allowed_original_amount"] * 100),
                                              covered_issues=exception["covered_issues"],
                                              cancellation_id=exception["cancellation_id"],
                                              source_page=update["page_number"])
        if old:
            snapshot["claims"][snapshot["claims"].index(old)] = claim
        else:
            snapshot["claims"].append(claim)
        claims[claim_id] = claim

    # A new claim revision invalidates old claim decisions; only this batch's
    # exact current revision/packet/actor can restore current authorization.
    for row in sheets["Review ledger"]:
        if row["Arrival batch"] != batch_number or row["Subject type"] != "claim":
            continue
        claim = claims.get(row["Subject reference"])
        packet = packets.get(row["Decision reference"])
        trip = trips.get(claim["trip_id"]) if claim else None
        person = people.get(trip["Employee ID"]) if trip else None
        roles = str(row["Review roles"] or "").splitlines()
        ledgers = {x["Ledger reference"] for x in sheets["Budget"]
                   if person and x["Department"] == person["Department"]
                   and x["Project"] == person["Project"]
                   and str(x["Budget period"]) == str(person["Budget period"])}
        valid = (claim and packet and person and int(row["Revision"]) == claim["revision"]
                 and roles and all(role in ROLES and row["Reviewer"] == person[ROLES[role]] for role in roles)
                 and packet["Employee ID"] == person["Employee ID"]
                 and packet["Trip reference"] == claim["trip_id"]
                 and int(packet["Trip revision"]) == claim["trip_revision"]
                 and packet["Policy revision"] == source["source_version"]
                 and source["source_version"] in str(row["Source revisions"] or "").splitlines()
                 and set(str(packet["Expense references"] or "").splitlines()) == {x["cost_id"] for x in claim["lines"]}
                 and set(str(packet["Budget record references"] or "").splitlines()) == ledgers)
        if not valid:
            issue(row["Decision reference"], "Current decision, actor or packet invalid",
                  "Travel Administration", "Verify current subject, revision, authority and packet")
            continue
        claim["decision_ids"].append(row["Decision reference"])
        if row["Outcome"] == "return":
            claim.update(status="held", reason=f"Returned by {roles}: {row['Reason']}",
                         next_owner="Travel Administration")
        elif row["Outcome"] == "reject":
            claim.update(status="rejected", reason=f"Rejected by {roles}: {row['Reason']}", next_owner=None)

    # Exact redelivery is idempotent. A different payload under the same ID
    # remains an owned issue and cannot erase the first admitted event.
    current_cancellations = deliveries(sheets["Travel cancellations"], "Cancellation activity reference", batch_number)
    for row, conflict in sorted(current_cancellations, key=lambda pair: pair[0]["Action"] != "requested"):
        event_id = row["Cancellation activity reference"]
        if conflict:
            issue(event_id, "Conflicting cancellation event replay", "Travel Administration",
                  "Resolve immutable event payload conflict", cancellation_id=conflict["Cancellation reference"])
            continue
        cancellation_id = row["Cancellation reference"]
        prior = cancellations.get(cancellation_id)
        trip = trips.get(row["Trip reference"])
        person = people.get(trip["Employee ID"]) if trip else None
        valid = (trip and person and row["Trip revision"] == trip["Trip revision"]
                 and row["Permit reference"] == trip["Permit reference"]
                 and row["Permit revision"] == trip["Permit revision"])
        if row["Action"] == "requested":
            if not valid or prior or row["Acting employee or supervisor"] != person["Employee ID"]:
                issue(event_id, "Cancellation initiation invalid", "Travel Administration",
                      "Verify employee and exact trip/permit revision")
                continue
            affected = [x["claim_id"] for x in snapshot["claims"] if x["trip_id"] == row["Trip reference"]]
            original = [x["request_id"] for x in snapshot["requests"] if x["claim_id"] in affected]
            unresolved = bool(affected or original or trip["First commitment date"])
            issue_id = f"cancellation-{cancellation_id}-costs" if unresolved else None
            if issue_id:
                issue(issue_id, "Cancellation affects paid costs or commitments", "Finance",
                      "Provide current cost disposition and required Finance resolution")
            prior = dict(cancellation_id=cancellation_id, target_type=row["Cancelled subject"],
                         trip_id=row["Trip reference"], trip_revision=int(row["Trip revision"]),
                         permit_id=row["Permit reference"],
                         permit_revision=int(row["Permit revision"]) if row["Permit revision"] is not None else None,
                         status="requested", admitted_cancellation_event_ids=[event_id],
                         requested_at=_iso(row["Activity time (UTC)"]), confirmed_at=None, effective_at=None,
                         affected_claim_ids=affected, original_request_ids=original,
                         financial_status="unresolved" if unresolved else "no-financial-effect",
                         next_owner=person["Supervisor"], reason="Employee requested; supervisor confirmation pending",
                         issue_record_ids=[issue_id] if issue_id else [])
            cancellations[cancellation_id] = prior
            snapshot["travel_cancellations"].append(prior)
        elif row["Action"] == "confirmed":
            if (not valid or not prior or prior["status"] != "requested"
                    or row["Acting employee or supervisor"] != person["Supervisor"]
                    or row["Initiation activity reference"] != prior["admitted_cancellation_event_ids"][0]
                    or row["Cancelled subject"] != prior["target_type"]
                    or row["Trip reference"] != prior["trip_id"]
                    or _iso(row["Activity time (UTC)"]) <= prior["requested_at"]
                    or row["Effective time (UTC)"] != row["Activity time (UTC)"]):
                issue(event_id, "Cancellation confirmation invalid", "Travel Administration",
                      "Verify supervisor, exact initiation, subject and occurrence time")
                continue
            prior.update(status="confirmed", confirmed_at=_iso(row["Activity time (UTC)"]),
                         effective_at=_iso(row["Effective time (UTC)"]),
                         next_owner="Finance" if prior["financial_status"] == "unresolved" else None,
                         reason="Supervisor confirmed; financial disposition pending" if prior["financial_status"] == "unresolved"
                                else "Supervisor confirmed; no financial effect")
            prior["admitted_cancellation_event_ids"].append(event_id)
        else:
            issue(event_id, "Unknown cancellation action", "Travel Administration", "Verify source action")
            continue

    for row, conflict in deliveries(sheets["Finance activity"], "Activity reference", batch_number):
        event_id = row["Activity reference"]
        if conflict:
            issue(event_id, "Conflicting Finance event replay", "Finance",
                  "Resolve immutable event payload conflict", claim_id=conflict["Claim reference"],
                  request_id=conflict["Request reference"])
            continue
        request = requests.get(row["Request reference"])
        claim = claims.get(row["Claim reference"])
        trip = trips.get(claim["trip_id"]) if claim else None
        person = people.get(trip["Employee ID"]) if trip else None
        event_type = row["Activity type"]
        valid = (claim and person and row["Finance officer"] == person["Finance officer"]
                 and row["Payee ID"] == person["Payee ID"]
                 and row["Currency"] == "EUR" and row["Activity time (UTC)"] is not None)
        if event_type == "accepted":
            valid = (valid and request is None and row["Request reference"]
                     and claim["allowed_cents"] is not None
                     and claim["status"] not in ("rejected", "withdrawn")
                     and row["Amount (EUR)"] is None
                     and not any(c["trip_id"] == claim["trip_id"] and c["trip_revision"] == claim["trip_revision"]
                                 and c["status"] == "requested" for c in cancellations.values())
                     and not any(old["claim_id"] == claim["claim_id"] and old["status"] != "cancelled"
                                 for old in requests.values()))
            try:
                amount = cents(row["Obligation (EUR)"])
            except (ValueError, TypeError):
                valid = False
            if valid and amount != claim["allowed_cents"]:
                valid = False
            if valid:
                request = dict(request_id=row["Request reference"], claim_id=claim["claim_id"],
                               revision=claim["revision"], amount_cents=amount,
                               payee=row["Payee ID"], currency="EUR", status="accepted",
                               decision_ids=claim["decision_ids"].copy())
                requests[request["request_id"]] = request
                snapshot["requests"].append(request)
        else:
            valid = (valid and request and request["claim_id"] == claim["claim_id"]
                     and request["payee"] == row["Payee ID"]
                     and event_type in ("settled", "refund", "retry_authorized", "cancelled", "adjustment", "resolution"))
            if valid and event_type in ("settled", "refund"):
                try:
                    amount = cents(row["Amount (EUR)"])
                except (ValueError, TypeError):
                    valid = False
                if valid and event_type == "refund":
                    original = row["Original activity reference"]
                    old = transfers.get(original)
                    valid = bool(old and old[0] == request["request_id"]
                                 and refunded.get(original, 0) + amount <= old[1])
                if valid and event_type == "settled":
                    transfers[event_id] = (request["request_id"], amount)
                    claim["paid_cents"] += amount
                    if request["status"] == "cancelled":
                        issue(f"finance-{claim['claim_id']}-late-transfer",
                              "Transfer arrived after Finance cancellation", "Finance",
                              "Confirm actual request status and transfer disposition")
                    else:
                        request["status"] = "settled"
                elif valid:
                    refunded[original] = refunded.get(original, 0) + amount
                    claim["paid_cents"] -= amount
            elif valid and row["Amount (EUR)"] is not None:
                valid = False
            if valid and event_type in ("adjustment", "resolution"):
                try:
                    amount = cents(row["Obligation (EUR)"])
                except (ValueError, TypeError):
                    valid = False
                if valid and event_type == "adjustment":
                    request["amount_cents"] = amount
                    request.pop("resolution_revision", None)
                    request.pop("resolution_event_id", None)
                if valid and event_type == "resolution":
                    valid = amount == claim["allowed_cents"] == request["amount_cents"]
                    if valid:
                        request["resolution_revision"] = claim["revision"]
                        request["resolution_event_id"] = event_id
            elif valid and event_type == "retry_authorized":
                request["status"] = "accepted"
                for old_id, old_row in earlier_finance.items():
                    if (old_row["Request reference"] == request["request_id"]
                            and old_row["Activity type"] == "failed"):
                        issues.pop(f"finance-{old_id}", None)
            elif valid and event_type == "cancelled":
                request["status"] = "cancelled"
                for old_id, old_row in earlier_finance.items():
                    if (old_row["Request reference"] == request["request_id"]
                            and old_row["Activity type"] == "cancellation_requested"):
                        issues.pop(f"finance-{old_id}", None)
        if not valid:
            issue(event_id, "Finance event cannot be admitted", "Finance",
                  "Verify request, event identity, amount, payee, currency, actor and linked transfer",
                  request_id=row["Request reference"], claim_id=request["claim_id"] if request else row["Claim reference"])
            continue
        earlier_finance[event_id] = row
        snapshot["admitted_event_ids"].append(event_id)

    reviews = permit_reviews(sheets, batch_number, source)
    snapshot["permit_reviews"] = reviews

    # Rebuild readiness from current facts after all source facts in the batch.
    paid_by_request = _net_by_request(transfers, refunded)
    finance_rows = earlier_finance
    current_decisions = {row["Decision reference"]: row for row in sheets["Review ledger"]}
    for claim in snapshot["claims"]:
        claim_id = claim["claim_id"]
        trip = trips[claim["trip_id"]]
        person = people[trip["Employee ID"]]
        if claim["allowed_cents"] is not None:
            claim["balance_cents"] = claim["allowed_cents"] - claim["paid_cents"]
        request_list = [x for x in snapshot["requests"] if x["claim_id"] == claim_id]
        request_ids = {x["request_id"] for x in request_list}
        cancelled_trip = [x for x in snapshot["travel_cancellations"]
                          if x["trip_id"] == claim["trip_id"] and x["status"] == "confirmed"]
        exception = claim.get("finance_exception") or {}
        covered = str(exception.get("covered_issues") or "").lower()
        cancellation_context_valid = not cancelled_trip or all(
            exception.get("cancellation_id") == x["cancellation_id"]
            and "travel cancellation" in covered for x in cancelled_trip)
        roles = set()
        cancellation_packets_valid = True
        for decision_id in claim["decision_ids"]:
            row = current_decisions[decision_id]
            if row["Outcome"] == "approve" and int(row["Revision"]) == claim["revision"]:
                packet = packets[decision_id]
                packet_cancellations = set(str(packet["Travel cancellation references"] or "").splitlines())
                if not {x["cancellation_id"] for x in cancelled_trip} <= packet_cancellations:
                    cancellation_packets_valid = False
                roles.update(str(row["Review roles"]).splitlines())
        required = {"administration", "budget_owner", "supervisor"}
        if claim["allowed_cents"] is not None and claim["allowed_cents"] > 100000:
            required.add("director")
        approval_valid = required <= roles and cancellation_packets_valid
        active_requests = [x for x in request_list if x["status"] != "cancelled"]
        resolved = [x for x in active_requests if x.get("resolution_revision") == claim["revision"]]
        resolution = bool(resolved)
        pending_cancellation = next((x for x in cancellations.values()
                                     if x["trip_id"] == claim["trip_id"]
                                     and x["trip_revision"] == claim["trip_revision"]
                                     and x["status"] == "requested"), None)
        relevant_cancellations = {x["cancellation_id"] for x in cancellations.values()
                                  if claim_id in x["affected_claim_ids"]}
        blocking_issue = next((x for x in issues.values()
                               if x.get("claim_id") == claim_id or x.get("request_id") in request_ids
                               or x.get("cancellation_id") in relevant_cancellations), None)
        for cancellation in cancelled_trip:
            # Before first acceptance, a bound cost disposition and fresh
            # cancellation-aware reviews establish the claim basis. Otherwise
            # an explicit Finance resolution is required.
            pre_acceptance = not cancellation["original_request_ids"]
            resolved_after_confirmation = any(
                x["request_id"] in cancellation["original_request_ids"]
                and _iso(finance_rows[x["resolution_event_id"]]["Activity time (UTC)"]) >= cancellation["confirmed_at"]
                for x in resolved)
            if (not blocking_issue and cancellation_context_valid and approval_valid
                    and (pre_acceptance or resolved_after_confirmation)):
                cancellation.update(financial_status="resolved", next_owner=None,
                                    reason="Bound cost disposition, current reviews and Finance state agree")
                for issue_id in cancellation["issue_record_ids"]:
                    issues.pop(issue_id, None)
                cancellation["issue_record_ids"] = []
        unresolved_cancellation = any(x["financial_status"] == "unresolved" for x in cancelled_trip)
        if claim["status"] in ("withdrawn", "rejected"):
            continue
        if blocking_issue:
            claim.update(status="held", next_owner=blocking_issue["owner"], reason=blocking_issue["reason"])
        elif pending_cancellation:
            claim.update(status="held", next_owner=pending_cancellation["next_owner"],
                         reason=f"Cancellation {pending_cancellation['cancellation_id']} requested; confirmation pending")
        elif claim["allowed_cents"] is None or any(x["status"] == "unresolved" for x in claim["lines"]):
            claim.update(status="held", next_owner="Travel Administration",
                         reason="Line evidence or monetary basis unresolved")
        elif not cancellation_context_valid or not cancellation_packets_valid:
            claim.update(status="held", next_owner="Finance" if cancelled_trip else "Travel Administration",
                         reason="Current cancellation cost disposition or cancellation-aware review missing")
        elif (claim["allowed_cents"] == 0 and not claim["paid_cents"] and not request_list
              and not unresolved_cancellation and not any(current_decisions[d]["Outcome"] == "return"
                                                         for d in claim["decision_ids"])):
            claim.update(status="closed-no-payment", next_owner=None,
                         reason="Zero entitlement after line review; no reimbursement due")
        elif not approval_valid:
            claim.update(status="held", next_owner="Travel Administration",
                         reason="Required current claim approvals missing")
        elif unresolved_cancellation:
            claim.update(status="held", next_owner="Finance",
                         reason="Confirmed cancellation requires Finance disposition or resolution")
        elif any(x["status"] == "cancelled" and paid_by_request.get(x["request_id"], 0)
                 for x in request_list) or f"finance-{claim_id}-late-transfer" in issues:
            claim.update(status="held", next_owner="Finance",
                         reason="Late transfer after Finance cancellation requires resolution")
            issue(f"finance-{claim_id}-late-transfer", claim["reason"], "Finance",
                  "Confirm status and disposition of transfer on cancelled request")
        elif any(x["status"] == "cancel-pending" for x in request_list):
            claim.update(status="held", next_owner="Finance",
                         reason="Finance cancellation pending; replacement request held")
        elif claim["balance_cents"] is not None and claim["balance_cents"] < 0:
            claim.update(status="held", next_owner="Finance",
                         reason="Confirmed payment exceeds supported obligation")
            issue(f"finance-{claim_id}-overpayment", claim["reason"], "Finance",
                  "Confirm linked refund and explicit Finance resolution")
        elif any(x["revision"] != claim["revision"] and x not in resolved for x in active_requests):
            claim.update(status="held", next_owner="Finance",
                         reason="Revised claim requires Finance resolution of the original request")
        elif claim["paid_cents"] and claim["balance_cents"] == 0 and request_list:
            adjustment = any(row["Activity type"] == "adjustment" and row["Request reference"] in
                             {x["request_id"] for x in request_list} and event_id in snapshot["admitted_event_ids"]
                             for event_id, row in finance_rows.items())
            obligation = sum(x["amount_cents"] for x in active_requests)
            if obligation != claim["allowed_cents"]:
                claim.update(status="held", next_owner="Finance", reason="Current accepted obligation differs from entitlement")
            elif (adjustment or f"finance-{claim_id}-overpayment" in issues) and not resolution:
                claim.update(status="held", next_owner="Finance",
                             reason="Post-payment adjustment or overpayment requires explicit Finance resolution")
            else:
                claim.update(status="closed-reimbursed", next_owner=None,
                             reason="Current reviews, obligation, confirmed net paid and Finance resolutions agree")
                issues.pop(f"finance-{claim_id}-overpayment", None)
        elif claim["paid_cents"]:
            claim.update(status="pending", next_owner="Finance", reason="Partial settlement pending")
        elif request_list and all(x["status"] != "cancelled" for x in request_list):
            claim.update(status="ready", next_owner="Finance", reason="Current reviews and accepted request agree")
        else:
            claim.update(status="ready", next_owner="Travel Administration",
                         reason="Current reviews support payment request preparation")
        apply_permit_review(claim, reviews)
        if claim["status"] == "held":
            issue(f"claim-{claim_id}-r{claim['revision']}", claim["reason"],
                  claim["next_owner"] or "Travel Administration",
                  "Supply current evidence, approval or Finance resolution")
        else:
            issues.pop(f"claim-{claim_id}-r{claim['revision']}", None)
    snapshot.update(batch_id=f"batch-{batch_number}",
                    predecessor=dict(path=prior_path.name, sha256=hashlib.sha256(prior_bytes).hexdigest()),
                    issues=list(issues.values()))
    record_review_context(snapshot, sheets)
    snapshot["budget_review"] = budget_review(snapshot, sheets)
    Draft202012Validator(json.loads((root / "snapshot.schema.json").read_text())).validate(snapshot)
    output = run / "batches" / f"batch-{batch_number}.json"
    if write:
        with output.open("xb") as file:
            file.write((json.dumps(snapshot, indent=2, ensure_ascii=False) + "\n").encode())
    return output, snapshot


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    parser.add_argument("batch", type=int, choices=(3, 4))
    parser.add_argument("--root", type=Path, default=Path("."))
    args = parser.parse_args()
    path, state = apply_batch(args.root, args.run_id, args.batch)
    print(f"Sealed {path}: {len(state['claims'])} claims, {len(state['admitted_event_ids'])} Finance events")
