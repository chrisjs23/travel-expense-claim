"""Apply later claim and Finance batches, including retained supplemental FX evidence."""

import argparse
import hashlib
import json
from copy import deepcopy
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from jsonschema import Draft202012Validator

from batch1 import cents, original_claim_lines
from capture import workbook_business_version
from receipts import load_receipts
from updates import read_updates
from payment_proposals import accept_proposal, prepare_proposals
from permit import apply_permit_review, permit_reviews
from cancellation_reconciliation import (archive_revision, cancellations_through, reconcile_cancellations,
                                         retire_prior_reviews, same_trip, travel_states)
from event_history import cancellation_deliveries, deliveries, native_arrivals, visible_registers
from fx_delivery import merge_rate, rate_binding, read_bound_rate
from fx_recheck import recheck_fx
from review_context import current_role_decisions, record_decision_evidence, record_review_context
from revision_review import (admit_claim_reviews, canonical_claim_decisions, cancellation_costs_covered,
                             packet_issue, record_cancellation_findings)
from budget import budget_review
from queue_run import seal_case_actions
from snapshot_chain import check_prefix
from workbook import load_registers
from eligibility import exception_record, review_line
from prior_cost import apply_prior_cost
from event_rules import current_source_format, finance_delivery_order, finance_order, late_transfers, within_case_clock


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
    return review_line(line, trip, person, receipt, sheets, finding["source_ids"],
                       update["finance_exception"])


def _legacy_review_arrivals(snapshot, sheets, source, batch_number, claims, packets, trips, people,
                            cancellations, register_version, current_format, full_review, issue):
    """Reproduce the review rules recorded in snapshots sealed before arrival-v1."""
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
        valid = (claim and packet and person and row["Revision"] == claim["revision"]
                 and roles and all(role in ROLES and row["Reviewer"] == person[ROLES[role]] for role in roles)
                 and packet["Employee ID"] == person["Employee ID"]
                 and packet["Trip reference"] == claim["trip_id"]
                 and packet["Trip revision"] == claim["trip_revision"]
                 and packet["Policy revision"] == source["source_version"]
                 and source["source_version"] in str(row["Source revisions"] or "").splitlines()
                 and set(str(packet["Expense references"] or "").splitlines()) == {x["cost_id"] for x in claim["lines"]}
                 and set(str(packet["Budget record references"] or "").splitlines()) == ledgers)
        problem = None
        if valid and (full_review or current_format) and "submitted_date" in claim:
            problem = packet_issue(row, packet, trip, claim, cancellations.values(), register_version,
                                   source["case_clock"])
            if current_format and problem is None:
                if packet["Reviewed estimate (EUR)"] is not None:
                    problem = "Claim review packet contains permit-only estimate, not a reviewed claim amount"
            if current_format and problem is None:
                accepted_ids = {proposal["request_id"] for proposal in snapshot.get("payment_proposals", [])
                                if proposal["claim_id"] == claim["claim_id"]
                                and proposal["revision"] == claim["revision"]
                                and proposal["status"] == "accepted"}
                decision_time = row["Decision time (UTC)"].replace(tzinfo=timezone.utc)
                if any(event["Activity type"] == "accepted"
                       and event["Request reference"] in accepted_ids
                       and isinstance(event["Activity time (UTC)"], datetime)
                       and event["Activity time (UTC)"].replace(tzinfo=timezone.utc) <= decision_time
                       for event in sheets["Finance activity"]):
                    problem = "Review decision occurred after Finance accepted this claim revision"
            if (row["Outcome"] not in ("approve", "return", "reject") or not row["Reason"]
                    or (len(roles) > 1 and set(roles) != {"budget_owner", "supervisor"})):
                problem = "Review decision has invalid roles, outcome or reason"
        if not valid or problem:
            issue(row["Decision reference"], problem or "Current decision, actor or packet invalid",
                  "Travel Administration", "Verify current subject, revision, authority and packet")
            continue
        claim["decision_ids"].append(row["Decision reference"])
        if current_format:
            record_decision_evidence(claim, row)
        if row["Outcome"] == "return":
            claim.update(status="held", reason=f"Returned by {roles}: {row['Reason']}",
                         next_owner="Travel Administration")
        elif row["Outcome"] == "reject":
            claim.update(status="rejected", reason=f"Rejected by {roles}: {row['Reason']}", next_owner=None)


def apply_batch(root, run_id, batch_number, write=True):
    if batch_number < 3:
        raise ValueError("Later batch processing starts at batch 3")
    run = root / "artifacts/runs" / run_id
    prior_path = run / "batches" / f"batch-{batch_number - 1}.json"
    prior_bytes = prior_path.read_bytes()
    snapshot = deepcopy(json.loads(prior_bytes))
    source = json.loads((run / "sources.json").read_text())
    check_prefix(run, source, batch_number - 1)
    register_path = _read_bound(run, source, "registers")
    sheets = load_registers(register_path)
    predecessor = dict(path=prior_path.name, sha256=hashlib.sha256(prior_bytes).hexdigest())
    return process_arrival(root, run, batch_number, snapshot, source, sheets, register_path, predecessor, write)


def process_arrival(root, run, batch_number, snapshot, source, sheets, register_path, predecessor,
                    write, originals=None):
    current_format = current_source_format(source)
    arrival_rules = snapshot.get("admission_rules") == "arrival-v1"
    request_bound = snapshot.get("cancellation_reconciliation") == "request-bound"
    case_actions = snapshot.get("operational_handoff") == "case-actions-v1"
    if case_actions:
        for claim in snapshot["claims"]:
            if "assessment_reason" in claim:
                claim["reason"] = claim.pop("assessment_reason")
                claim.pop("next_step_id")
                claim.pop("next_action")
    clock_issues = {}
    if arrival_rules:
        sheets, clock_issues = visible_registers(sheets, batch_number, source)
    full_review = snapshot.get("revision_review") == "full" or current_format
    register_version = workbook_business_version(register_path) if full_review and not arrival_rules else None
    case_day = date.fromisoformat(source["case_clock"]["date"])
    case_zone = ZoneInfo(source["case_clock"]["timezone"])
    receipts = load_receipts(_read_bound(run, source, "receipts"))
    updates = read_updates(_read_bound(run, source, "claim-updates"))
    if arrival_rules:
        updates = [u for u in updates if u["arrival_batch"] <= batch_number]
    claims = {x["claim_id"]: x for x in snapshot["claims"]}
    requests = {x["request_id"]: x for x in snapshot["requests"]}
    cancellations = {x["cancellation_id"]: x for x in snapshot["travel_cancellations"]}
    issues = {x["record_id"]: x for x in snapshot["issues"]}
    trips = {x["Trip reference"]: x for x in sheets["Trips"]}
    people = {x["Employee ID"]: x for x in sheets["People"]}
    packets = {x["Decision reference"]: x for x in sheets["Review packets"]}
    revalued_claim_ids = None
    if batch_number > 4:
        # Earlier snapshots and the native workbook keep exactly the rates available to them.
        for number in range(5, batch_number):
            old = json.loads((run / "batches" / f"batch-{number}.json").read_bytes())
            if "fx_delivery" in old:
                merge_rate(sheets, read_bound_rate(run, old, source))
        snapshot.pop("fx_delivery", None)
        reply = run / "replies" / f"batch-{batch_number}.json"
        native = current_format and (batch_number in native_arrivals(sheets, updates) or bool(clock_issues))
        if reply.exists():
            binding, rate = rate_binding(reply.read_bytes(), batch_number, source)
            merge_rate(sheets, rate)
            snapshot["fx_delivery"] = binding
            changed = recheck_fx(snapshot, sheets, receipts, updates, _read_bound(run, source, "initial-claims"),
                                 rate, binding)
            if not native:
                revalued_claim_ids = changed
        elif not native:
            raise ValueError(f"No native arrival or retained FX delivery for batch {batch_number}")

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

    cost_scoped = snapshot.get("line_eligibility") == "cost-scoped"
    pending_line_reviews = []
    reviews = permit_reviews(sheets, batch_number, source, arrival_rules=arrival_rules)
    if arrival_rules:
        # A permit reply can change the eligibility of previously submitted costs.
        old_permits = snapshot.get("permit_reviews", {})
        for claim in claims.values():
            trip_id = claim["trip_id"]
            if batch_number > 1 and old_permits.get(trip_id) == reviews.get(trip_id):
                continue
            if claim.get("update_source"):
                facts = next(u for u in updates if u["claim_id"] == claim["claim_id"]
                             and u["revision"] == claim["revision"] and u["arrival_batch"] < batch_number
                             and u["page_number"] == claim["update_source"]["page"])
                source_id = "claim-updates"
            else:
                if originals is None:
                    originals = original_claim_lines(_read_bound(run, source, "initial-claims"))
                facts = originals[claim["claim_id"]]
                facts = dict(facts, lines=list(facts["lines"].values()))
                source_id = "initial-claims"
            cid = claim["claim_id"]
            trip = trips.get(trip_id)
            person = people.get(facts["employee_id"])
            if case_actions:
                claim["claimant_id"] = facts["employee_id"]
            claim["submitted_date"] = facts["submitted_date"].isoformat()
            if not trip or not person or facts["employee_id"] != trip["Employee ID"]:
                issue(cid, "Claimant identity differs from the employee on the linked trip",
                      "Travel Administration", "Verify claimant and trip identity", claim_id=cid)
            if (not trip or facts["trip_revision"] != trip["Trip revision"]
                    or facts["submitted_date"] > case_day):
                issue(f"update-{cid}-r{claim['revision']}", "Claim identity, trip revision or submission date invalid",
                      "Travel Administration", "Verify the trip revision and submission date", claim_id=cid)
            original_dates = {line["cost_id"]: line.get("first_submitted_date") for line in claim["lines"]}
            for line in facts["lines"]:
                if original_dates.get(line["cost_id"]):
                    line["first_submitted_date"] = date.fromisoformat(original_dates[line["cost_id"]])
            pending_line_reviews.append((claim, facts, trip, person, source_id))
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
                or (old and not current_format
                    and people[trips[old["trip_id"]]["Employee ID"]]["Employee ID"] != update["employee_id"])
                or (current_format and update["submitted_date"] > case_day)):
            issue(f"update-{claim_id}-r{update['revision']}", "Claim update identity or revision invalid",
                  "Travel Administration", "Verify source claim, employee and trip revision")
            continue
        exception = update["finance_exception"]
        if not cost_scoped and exception and (exception["authorizing_officer"] != person["Finance officer"]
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
        if cost_scoped:
            # Bind any exception after this batch's cancellation confirmations have been checked.
            lines = []
        else:
            lines = [_line(update, line, trip, person, sheets, receipts, claims, prior_obligations)
                     for line in update["lines"]]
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
        if case_actions:
            claim["claimant_id"] = update["employee_id"]
        if request_bound and old:
            archive_revision(claim, old)
        if cost_scoped:
            pending_line_reviews.append((claim, update, trip, person, "claim-updates"))
        if full_review:
            claim["submitted_date"] = update["submitted_date"].isoformat()
        if update["status"] == "withdrawn":
            claim.update(status="withdrawn", next_owner="Finance" if claim["paid_cents"] else None,
                         reason="Withdrawn revision; prior transfers retained for Finance reconciliation"
                                if claim["paid_cents"] else "Withdrawn before reimbursement")
            if claim["paid_cents"]:
                issue(f"finance-{claim_id}-withdrawal", "Withdrawal retains confirmed payment",
                      "Finance", "Provide disposition of prior confirmed transfer")
        if exception and not cost_scoped:
            claim["finance_exception"] = dict(officer=exception["authorizing_officer"],
                                              cost_id=exception["cost_id"],
                                              allowed_original_cents=int(exception["allowed_original_amount"] * 100),
                                              covered_issues=exception["covered_issues"],
                                              cancellation_id=exception["cancellation_id"],
                                              source_page=update["page_number"])
            if full_review:
                claim["finance_exception"]["reason"] = exception["reason"]
        if old:
            snapshot["claims"][snapshot["claims"].index(old)] = claim
        else:
            snapshot["claims"].append(claim)
        claims[claim_id] = claim

    # Exact redelivery is idempotent. A different payload under the same ID
    # remains an owned issue and cannot erase the first admitted event.
    trip_versions = {(t["Trip reference"], t["Trip revision"]): t for t in sheets["Trips"]}
    rows = sheets["Travel cancellations"]
    if current_format:
        admitted_cancellations = {event for c in cancellations.values() for event in c["admitted_cancellation_event_ids"]}
        current_cancellations = cancellation_deliveries(rows, batch_number, admitted_cancellations, issues)
    else:
        current_cancellations = sorted(deliveries(rows, "Cancellation activity reference", batch_number),
                                       key=lambda pair: pair[0]["Action"] != "requested")
    for row, conflict in current_cancellations:
        event_id = row["Cancellation activity reference"]
        if conflict:
            issue(event_id, "Conflicting cancellation event replay", "Travel Administration",
                  "Resolve immutable event payload conflict", cancellation_id=conflict["Cancellation reference"])
            continue
        cancellation_id = row["Cancellation reference"]
        prior = cancellations.get(cancellation_id)
        trip = (trip_versions.get((row["Trip reference"], row["Trip revision"])) if request_bound
                else trips.get(row["Trip reference"]))
        person = people.get(trip["Employee ID"]) if trip else None
        valid = (trip and person and row["Trip revision"] == trip["Trip revision"]
                 and row["Permit reference"] == trip["Permit reference"]
                 and row["Permit revision"] == trip["Permit revision"])
        if arrival_rules:
            valid = valid and row["Cancelled subject"] in ("trip", "permit") and (
                row["Cancelled subject"] != "permit" or bool(trip["Permit reference"]))
        if current_format:
            valid = bool(valid and within_case_clock(row["Activity time (UTC)"], source))
        if row["Action"] == "requested":
            if (not valid or prior or row["Acting employee or supervisor"] != person["Employee ID"]
                    or (current_format and (row["Initiation activity reference"] is not None
                                            or row["Effective time (UTC)"] is not None))):
                issue(event_id, "Cancellation initiation invalid", "Travel Administration",
                      "Verify employee and exact trip/permit revision",
                      **(dict(cancellation_id=cancellation_id) if request_bound else {}))
                continue
            affected = [x["claim_id"] for x in snapshot["claims"] if x["trip_id"] == row["Trip reference"]
                        and (not full_review or x["trip_revision"] == row["Trip revision"])]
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
                    or (current_format and (row["Trip revision"] != prior["trip_revision"]
                                            or row["Permit reference"] != prior["permit_id"]
                                            or row["Permit revision"] != prior["permit_revision"]))
                    or _iso(row["Activity time (UTC)"]) <= prior["requested_at"]
                    or row["Effective time (UTC)"] != row["Activity time (UTC)"]):
                issue(event_id, "Cancellation confirmation invalid", "Travel Administration",
                      "Verify supervisor, exact initiation, subject and occurrence time",
                      **(dict(cancellation_id=cancellation_id) if request_bound else {}))
                continue
            prior.update(status="confirmed", confirmed_at=_iso(row["Activity time (UTC)"]),
                         effective_at=_iso(row["Effective time (UTC)"]),
                         next_owner="Finance" if prior["financial_status"] == "unresolved" else None,
                         reason="Supervisor confirmed; financial disposition pending" if prior["financial_status"] == "unresolved"
                                else "Supervisor confirmed; no financial effect")
            prior["admitted_cancellation_event_ids"].append(event_id)
            issues.pop(event_id, None)
        else:
            issue(event_id, "Unknown cancellation action", "Travel Administration", "Verify source action")
            continue

    if request_bound:
        snapshot["travel_states"] = travel_states(sheets["Trips"], cancellations.values())
    merchant_costs = {row["Expense reference"] for row in sheets["Merchant payments"]}
    for claim, update, trip, person, source_id in pending_line_reviews:
        if claims[claim["claim_id"]] is not claim:
            continue
        claim["lines"] = []
        exception = update["finance_exception"]
        for cost in update["lines"]:
            source_ids = [source_id, "receipts", "registers"]
            if source_id == "initial-claims":
                source_ids = [source_id]
                if cost["cost_id"] in receipts:
                    source_ids.append("receipts")
                if cost["cost_id"] in merchant_costs:
                    source_ids.append("registers")
            line = review_line(cost, trip, person, receipts.get(cost["cost_id"]), sheets,
                               source_ids, exception, claim=update,
                               permit=reviews.get(claim["trip_id"]), cancellations=cancellations.values(),
                               timezone_name=source["case_clock"]["timezone"])
            apply_prior_cost(line, update, snapshot.get("payment_proposals", []), requests, paid_by_request)
            claim["lines"].append(line)
            if line.get("exception_evidence"):
                claim["finance_exception"] = exception_record(exception, update["page_number"])
        amounts = [line["allowed_cents"] for line in claim["lines"]]
        if exception and exception["cost_id"] not in {line["cost_id"] for line in claim["lines"]}:
            issue(f"claim-{claim['claim_id']}-r{claim['revision']}", "Finance exception references a cost outside the claim",
                  "Finance", "Verify the expense and revision on the Finance disposition", claim_id=claim["claim_id"])
            amounts.append(None)
        claim["allowed_cents"] = sum(amounts) if None not in amounts else None
        claim["balance_cents"] = (claim["allowed_cents"] - claim["paid_cents"]
                                  if claim["allowed_cents"] is not None else None)

    # A new claim revision invalidates old claim decisions; only this batch's
    # exact current revision/packet/actor can restore current authorization.
    if arrival_rules:
        represented_permits = set()
        for review in reviews.values():
            represented_permits.update(review["decision_ids"])
            represented_permits.update(review.get("invalid_decision_ids", []))
        for row in sheets["Review ledger"]:
            if (row["Arrival batch"] == batch_number and row["Subject type"] != "claim"
                    and row["Subject reference"] not in claims and row["Decision reference"] not in represented_permits):
                issue(row["Decision reference"], "Review reply has no matching subject or permit revision",
                      "Travel Administration", "Identify the trip, permit and decision packet", source_id="registers")
        for claim in claims.values():
            permit = reviews.get(claim["trip_id"], {})
            invalid = permit.get("invalid_decision_ids", [])
            if invalid:
                issue(f"permit-review-{permit['permit_id']}-{claim['claim_id']}",
                      "Invalid permit decision records: " + ", ".join(invalid),
                      "Travel Administration", "Verify permit reviewers, packet identity and source revisions for "
                      + ", ".join(invalid), claim_id=claim["claim_id"], permit_id=permit["permit_id"])
    else:
        _legacy_review_arrivals(snapshot, sheets, source, batch_number, claims, packets, trips, people,
                                cancellations, register_version, current_format, full_review, issue)

    snapshot["permit_reviews"] = reviews
    if full_review and not request_bound:
        record_cancellation_findings(snapshot, sheets, source["case_clock"]["timezone"])
    pending_reviews = [r for r in sheets["Review ledger"] if r["Arrival batch"] == batch_number]
    prepared_basis = None

    def review_through(cutoff=None):
        """Admit available replies and prepare proposals before the next Finance acceptance."""
        nonlocal pending_reviews, prepared_basis
        due, later = [], []
        for row in pending_reviews:
            when = row["Decision time (UTC)"]
            if cutoff is None or not isinstance(when, datetime) or when <= cutoff:
                due.append(row)
            else:
                later.append(row)
        visible = cancellations_through(cancellations.values(), cutoff) if request_bound else list(cancellations.values())
        basis = tuple((p["cancellation_id"], p["status"]) for p in visible)
        if prepared_basis == basis and not due:
            if request_bound and cutoff is None:
                record_cancellation_findings(snapshot, sheets, source["case_clock"]["timezone"])
                retire_prior_reviews(snapshot, packets)
            return
        pending_reviews = later
        evidence = dict(sheets)
        evidence["Finance activity"] = list(earlier_finance.values())
        admit_claim_reviews(snapshot, evidence, source, batch_number, issues, arriving=due)
        if "payment_proposals" in snapshot:
            context = dict(snapshot, issues=list(issues.values()), travel_cancellations=visible)
            if request_bound:
                if cutoff is not None:
                    # The proposal uses the travel basis at acceptance. Work on copies so a later
                    # confirmation cannot erase an earlier obligation in this same arrival batch.
                    context["claims"] = [deepcopy(c) if any(same_trip(c, p) for p in visible) else c
                                         for c in snapshot["claims"]]
                record_cancellation_findings(context, sheets, source["case_clock"]["timezone"])
                retire_prior_reviews(context, packets)
            ledger = canonical_claim_decisions(sheets, snapshot, batch_number)
            evidence["Review ledger"] = list(ledger.values())
            prepare_proposals(context, evidence, f"batch-{batch_number}")
        prepared_basis = basis

    if not arrival_rules and "payment_proposals" in snapshot:
        prepare_proposals(dict(snapshot, issues=list(issues.values())), sheets, f"batch-{batch_number}")
    finance_deliveries = list(deliveries(sheets["Finance activity"], "Activity reference", batch_number))
    if current_format:
        finance_deliveries.sort(key=finance_delivery_order if arrival_rules else finance_order)
    for row, conflict in finance_deliveries:
        event_id = row["Activity reference"]
        if conflict:
            issue(event_id, "Conflicting Finance event replay", "Finance",
                  "Resolve immutable event payload conflict", claim_id=conflict["Claim reference"],
                  request_id=conflict["Request reference"])
            continue
        if arrival_rules and row["Activity type"] == "accepted":
            review_through(row["Activity time (UTC)"])
        request = requests.get(row["Request reference"])
        claim = claims.get(row["Claim reference"])
        trip = trips.get(claim["trip_id"]) if claim else None
        person = people.get(trip["Employee ID"]) if trip else None
        event_type = row["Activity type"]
        event_problem = None
        if current_format and event_type == "accepted" and "payment_proposals" in snapshot:
            valid = (claim is not None and row["Currency"] == "EUR"
                     and row["Activity time (UTC)"] is not None)
        elif current_format and event_type != "accepted" and request:
            original_person = people.get(request.get("employee_id"))
            valid = (claim is not None and request["claim_id"] == claim["claim_id"]
                     and original_person is not None
                     and request.get("finance_officer") == original_person["Finance officer"]
                     and row["Finance officer"] == request["finance_officer"]
                     and row["Payee ID"] == request["payee"] == original_person["Payee ID"]
                     and row["Currency"] == request["currency"] == "EUR"
                     and row["Activity time (UTC)"] is not None)
        else:
            valid = (claim and person and row["Finance officer"] == person["Finance officer"]
                     and row["Payee ID"] == person["Payee ID"]
                     and row["Currency"] == "EUR" and row["Activity time (UTC)"] is not None)
        if valid and full_review:
            when = row["Activity time (UTC)"]
            valid = isinstance(when, datetime) and when.replace(tzinfo=timezone.utc).astimezone(case_zone).date() <= case_day
        if valid and current_format:
            valid = within_case_clock(row["Activity time (UTC)"], source)
        if valid and arrival_rules:
            valid = isinstance(row["Activity time (UTC)"], datetime)
            if event_type == "accepted":
                valid = valid and row["Amount (EUR)"] is None and row["Original activity reference"] is None
            else:
                valid = valid and (row["Amount (EUR)"] is None or event_type in ("settled", "refund"))
                valid = valid and (row["Obligation (EUR)"] is None or event_type in ("adjustment", "resolution"))
        if event_type == "accepted" and "payment_proposals" in snapshot:
            if arrival_rules and request is not None:
                valid = False
            request = accept_proposal(snapshot["payment_proposals"], row, person) if valid else None
            valid = request is not None
            if valid:
                requests[request["request_id"]] = request
                snapshot["requests"].append(request)
        elif event_type == "accepted":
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
                     and event_type in ("settled", "failed", "retry_authorized", "cancellation_requested",
                                        "cancelled", "refund", "adjustment", "resolution"))
            if valid and arrival_rules:
                admitted = set(snapshot["admitted_event_ids"])
                when = row["Activity time (UTC)"]
                prior_events = [event for key, event in earlier_finance.items()
                                if key in admitted and event["Request reference"] == request["request_id"]
                                and isinstance(event["Activity time (UTC)"], datetime)
                                and event["Activity time (UTC)"] < when]
                prior_types = {event["Activity type"] for event in prior_events}
                valid = "accepted" in prior_types
                link = row["Original activity reference"]
                if link:
                    valid = valid and any(event["Activity reference"] == link for event in prior_events)
                attempts = [event for event in prior_events if event["Activity type"] in ("failed", "retry_authorized")]
                latest = max(attempts, key=lambda event: event["Activity time (UTC)"], default={})
                last_failed = latest.get("Activity type") == "failed"
                if event_type == "settled":
                    valid = valid and not last_failed
                elif event_type in ("failed", "retry_authorized"):
                    valid = (valid and (event_type == "retry_authorized") == last_failed
                             and request["status"] not in ("cancel-pending", "cancelled"))
                elif event_type == "cancellation_requested":
                    valid = valid and not prior_types.intersection(("cancellation_requested", "cancelled"))
                elif event_type == "cancelled":
                    valid = valid and "cancellation_requested" in prior_types and "cancelled" not in prior_types
                elif event_type == "adjustment":
                    valid = valid and request["status"] != "cancelled"
                elif event_type == "resolution":
                    valid = valid and (bool(prior_types & {"settled", "adjustment", "cancelled"})
                                       or request["revision"] != claim["revision"])
            elif valid and current_format:
                admitted = set(snapshot["admitted_event_ids"])
                prior_events = [event for key, event in earlier_finance.items() if key in admitted
                                and event["Request reference"] == request["request_id"]
                                and event["Activity time (UTC)"] < row["Activity time (UTC)"]]
                valid = any(event["Activity type"] == "accepted" for event in prior_events)
                if event_type in ("retry_authorized", "cancelled"):
                    required = "failed" if event_type == "retry_authorized" else "cancellation_requested"
                    state = "held" if event_type == "retry_authorized" else "cancel-pending"
                    valid = valid and request["status"] == state and any(
                        event["Activity type"] == required for event in prior_events)
                elif event_type == "settled":
                    attempts = [event for event in prior_events if event["Activity type"] in ("failed", "retry_authorized")]
                    valid = valid and (not attempts or max(attempts, key=lambda e: e["Activity time (UTC)"])["Activity type"]
                                       == "retry_authorized")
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
                    if valid and full_review:
                        valid = earlier_finance[original]["Activity time (UTC)"] < row["Activity time (UTC)"]
                    if full_review and not valid:
                        event_problem = "Refund must identify an earlier settled transfer on the same request with enough unrecovered money"
                if valid and event_type == "settled":
                    transfers[event_id] = (request["request_id"], amount)
                    claim["paid_cents"] += amount
                    if request["status"] == "cancelled":
                        issue(f"finance-{claim['claim_id']}-late-transfer",
                              "Transfer arrived after Finance cancellation", "Finance",
                              "Confirm actual request status and transfer disposition",
                              **(dict(claim_id=claim["claim_id"], request_id=request["request_id"])
                                 if arrival_rules else {}))
                    elif arrival_rules and request["status"] == "cancel-pending":
                        pass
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
                    late_ids = late_transfers(prior_events, request["request_id"]) if current_format else set()
                    original = row["Original activity reference"]
                    if late_ids:
                        valid = (original in late_ids and original in transfers and amount == transfers[original][1]
                                 and bool(row["Reason"]))
                    else:
                        valid = amount == claim["allowed_cents"] == request["amount_cents"]
                    if valid and full_review:
                        when = row["Activity time (UTC)"]
                        valid = (all(when >= prior["Activity time (UTC)"] for key, prior in earlier_finance.items()
                                     if prior["Request reference"] == request["request_id"]
                                     and prior["Activity type"] == "adjustment"
                                     and key in snapshot["admitted_event_ids"])
                                 and all(_iso(when) >= c["confirmed_at"] for c in cancellations.values()
                                         if c["confirmed_at"] and request["request_id"] in c["original_request_ids"]))
                    if valid and late_ids:
                        dispositions = request.setdefault("finance_dispositions", [])
                        dispositions.append(dict(event_id=original, disposition_event_id=event_id,
                                                 amount_cents=amount, source_id="registers"))
                        admitted_rows = [r for k, r in earlier_finance.items() if k in admitted]
                        outstanding = any(late_transfers(admitted_rows, r["request_id"]) -
                                          {d["event_id"] for d in r.get("finance_dispositions", [])}
                                          for r in snapshot["requests"] if r["claim_id"] == claim["claim_id"])
                        if not outstanding:
                            issues.pop(f"finance-{claim['claim_id']}-late-transfer", None)
                    elif valid:
                        request["resolution_revision"] = claim["revision"]
                        request["resolution_event_id"] = event_id
            elif valid and event_type == "retry_authorized":
                request["status"] = "accepted"
                for old_id, old_row in earlier_finance.items():
                    if (old_row["Request reference"] == request["request_id"]
                            and old_row["Activity type"] == "failed"):
                        issues.pop(f"finance-{old_id}", None)
            elif valid and event_type == "failed":
                request["status"] = "held"
                claim.update(status="held", next_owner="Finance",
                             reason="Finance payment attempt failed; new attempt needs Finance authorization")
                issue(f"finance-{event_id}", "Payment attempt failed", "Finance",
                      "Authorize a retry or provide a Finance disposition",
                      claim_id=claim["claim_id"], request_id=request["request_id"])
            elif valid and event_type == "cancellation_requested":
                request["status"] = "cancel-pending"
                claim.update(status="held", next_owner="Finance",
                             reason="Finance cancellation requested; confirmation or status pending")
                issue(f"finance-{event_id}", "Finance cancellation is pending", "Finance",
                      "Confirm cancellation or actual payment status before replacement or closure",
                      claim_id=claim["claim_id"], request_id=request["request_id"])
            elif valid and event_type == "cancelled":
                request["status"] = "cancelled"
                for old_id, old_row in earlier_finance.items():
                    if (old_row["Request reference"] == request["request_id"]
                            and old_row["Activity type"] == "cancellation_requested"):
                        issues.pop(f"finance-{old_id}", None)
        if not valid:
            issue(event_id, event_problem or "Finance event cannot be admitted", "Finance",
                  "Verify request, event identity, amount, payee, currency, actor and linked transfer",
                  request_id=row["Request reference"], claim_id=request["claim_id"] if request else row["Claim reference"])
            continue
        earlier_finance[event_id] = row
        snapshot["admitted_event_ids"].append(event_id)

    if arrival_rules:
        review_through()
        sheets["Review ledger"] = list(canonical_claim_decisions(sheets, snapshot, batch_number).values())
    issues.update(clock_issues)
    # Rebuild readiness from current facts after all source facts in the batch.
    paid_by_request = _net_by_request(transfers, refunded)
    finance_rows = earlier_finance
    if request_bound:
        reconcile_cancellations(snapshot, sheets, batch_number, issues, finance_rows, paid_by_request)
    current_decisions = {row["Decision reference"]: row for row in sheets["Review ledger"]}
    current_settlements = {row["Claim reference"] for row, conflict in finance_deliveries
                          if not conflict and row["Activity type"] == "settled"
                          and row["Activity reference"] in snapshot["admitted_event_ids"]}
    for claim in snapshot["claims"]:
        claim_id = claim["claim_id"]
        if revalued_claim_ids is not None and claim_id not in revalued_claim_ids:
            continue
        trip = trips[claim["trip_id"]]
        person = people[trip["Employee ID"]]
        if claim["allowed_cents"] is not None:
            claim["balance_cents"] = claim["allowed_cents"] - claim["paid_cents"]
        terminal = claim.get("terminal_status") or claim["status"]
        if current_format and terminal in ("withdrawn", "rejected"):
            terminal_financial_effect = (claim_id in current_settlements or claim["paid_cents"] > 0 or any(
                request["claim_id"] == claim_id and request["status"] in ("accepted", "cancel-pending", "held")
                for request in snapshot["requests"]))
            if terminal_financial_effect:
                claim.update(status="held", terminal_status=terminal, next_owner="Finance",
                             reason="Terminal claim status has an active obligation or newly confirmed transfer")
                issue(f"finance-{claim_id}-terminal-obligation", claim["reason"], "Finance",
                      "Reconcile the live request or transfer before closing the claim", claim_id=claim_id)
                issue(f"claim-{claim_id}-r{claim['revision']}", claim["reason"], "Finance",
                      "Verify the original request and obtain a Finance disposition", claim_id=claim_id)
            elif arrival_rules and not claim.get("terminal_status"):
                claim.update(allowed_cents=0, balance_cents=0, next_owner=None)
            elif claim.get("terminal_status"):
                claim.update(status=terminal, next_owner=None, reason="Terminal claim and original request reconciled")
                issues.pop(f"finance-{claim_id}-terminal-obligation", None)
                issues.pop(f"claim-{claim_id}-r{claim['revision']}", None)
            continue
        request_list = [x for x in snapshot["requests"] if x["claim_id"] == claim_id]
        request_ids = {x["request_id"] for x in request_list}
        cancelled_trip = [x for x in snapshot["travel_cancellations"]
                          if x["trip_id"] == claim["trip_id"] and x["status"] == "confirmed"
                          and (not full_review or x["trip_revision"] == claim["trip_revision"])]
        exception = claim.get("finance_exception") or {}
        covered = str(exception.get("covered_issues") or "").lower()
        if full_review:
            cancellation_context_valid = all(cancellation_costs_covered(claim, x["cancellation_id"], request_bound=request_bound)
                                             for x in cancelled_trip)
        else:
            cancellation_context_valid = all(exception.get("cancellation_id") == x["cancellation_id"]
                                             and "travel cancellation" in covered for x in cancelled_trip)
        required = {"administration", "budget_owner", "supervisor"}
        if claim["allowed_cents"] is not None and claim["allowed_cents"] > 100000:
            required.add("director")
        if arrival_rules or (full_review and claim.get("update_source")):
            role_rows = current_role_decisions(claim["decision_ids"], current_decisions).items()
        else:
            role_rows = [(role, current_decisions[d]) for d in claim["decision_ids"]
                         for role in current_decisions[d]["Review roles"].splitlines()]
        roles = set()
        cancellation_ids = {x["cancellation_id"] for x in cancelled_trip}
        cancellation_packets_valid = True
        for role, row in role_rows:
            if row["Outcome"] == "approve" and row["Revision"] == claim["revision"]:
                packet = packets[row["Decision reference"]]
                if not cancellation_ids.issubset(str(packet["Travel cancellation references"] or "").splitlines()):
                    cancellation_packets_valid = False
                roles.add(role)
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
        consequence_ids = {key for x in cancellations.values() for key in x["issue_record_ids"]} if request_bound else set()
        blocking_issue = next((x for x in issues.values() if x["record_id"] not in consequence_ids and
                               (x.get("claim_id") == claim_id or x.get("request_id") in request_ids
                                or x.get("cancellation_id") in relevant_cancellations)), None)
        for cancellation in ([] if request_bound else cancelled_trip):
            # Before first acceptance, a bound cost disposition and fresh
            # cancellation-aware reviews establish the claim basis. Otherwise
            # an explicit Finance resolution is required.
            pre_acceptance = not cancellation["original_request_ids"]
            original_ids = set(cancellation["original_request_ids"])
            current_resolutions = [r for r in resolved if r["request_id"] in original_ids
                                   and _iso(finance_rows[r["resolution_event_id"]]["Activity time (UTC)"])
                                   >= cancellation["confirmed_at"]]
            resolved_after_confirmation = bool(current_resolutions)
            if full_review and not pre_acceptance:
                paid_before_confirmation = {request_id for event_id, (request_id, _) in transfers.items()
                                            if request_id in original_ids and
                                            _iso(finance_rows[event_id]["Activity time (UTC)"]) < cancellation["confirmed_at"]}
                reconciled = {r["request_id"] for r in current_resolutions
                              if r["request_id"] not in paid_before_confirmation
                              or paid_by_request.get(r["request_id"], 0) == r["amount_cents"]}
                resolved_after_confirmation = original_ids <= reconciled
            if (not blocking_issue and cancellation_context_valid and approval_valid
                    and (not full_review or claim["allowed_cents"] is not None)
                    and (pre_acceptance or resolved_after_confirmation)):
                cancellation.update(financial_status="resolved", next_owner=None,
                                    reason="Bound cost disposition, current reviews and Finance state agree")
                for issue_id in cancellation["issue_record_ids"]:
                    issues.pop(issue_id, None)
                cancellation["issue_record_ids"] = []
        unresolved_cancellation = any(x["financial_status"] == "unresolved" and not x.get("awaiting_settlement")
                                      for x in cancelled_trip)
        if claim["status"] in ("withdrawn", "rejected"):
            continue
        if blocking_issue:
            claim.update(status="held", next_owner=blocking_issue["owner"], reason=blocking_issue["reason"])
        elif pending_cancellation:
            claim.update(status="held", next_owner=pending_cancellation["next_owner"],
                         reason=f"Cancellation {pending_cancellation['cancellation_id']} requested; confirmation pending")
        elif claim["allowed_cents"] is None or any(x["status"] == "unresolved" for x in claim["lines"]):
            cost_hold = next((line for line in claim["lines"]
                              if line.get("prior_request_candidates") or line.get("exception_problem")
                              or request_bound and line.get("cancellation_findings") and line.get("owner")), None)
            claim.update(status="held", next_owner=cost_hold["owner"] if cost_hold else "Travel Administration",
                         reason=cost_hold["reason"] if cost_hold else "Line evidence or monetary basis unresolved")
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
            if full_review and claim["paid_cents"] > claim["allowed_cents"] and resolution:
                claim["reason"] = "Payment exceeds the revised obligation. Finance must verify a refund linked to the original transfer."
        elif ((not current_format and any(x["status"] == "cancelled" and paid_by_request.get(x["request_id"], 0)
                                          for x in request_list)) or f"finance-{claim_id}-late-transfer" in issues):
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
                    predecessor=predecessor,
                    issues=list(issues.values()))
    record_review_context(snapshot, sheets)
    snapshot["budget_review"] = budget_review(snapshot, sheets)
    if case_actions:
        seal_case_actions(snapshot, sheets, receipts, updates)
    Draft202012Validator(json.loads((root / "snapshot.schema.json").read_text())).validate(snapshot)
    output = run / "batches" / f"batch-{batch_number}.json"
    if write:
        output.parent.mkdir(exist_ok=True)
        with output.open("xb") as file:
            file.write((json.dumps(snapshot, indent=2, ensure_ascii=False) + "\n").encode())
    return output, snapshot


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    parser.add_argument("batch", type=int, help="Next business or supplemental batch, starting at 3")
    parser.add_argument("--root", type=Path, default=Path("."))
    args = parser.parse_args()
    path, state = apply_batch(args.root, args.run_id, args.batch)
    print(f"Sealed {path}: {len(state['claims'])} claims, {len(state['admitted_event_ids'])} Finance events")
