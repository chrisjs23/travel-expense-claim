"""Check a corrected claim against the native trip, review and cancellation records."""

from datetime import date, datetime, timezone
import hashlib
import json
from zoneinfo import ZoneInfo

from event_rules import within_case_clock


CLAIM_ROLES = {"administration": "Administration reviewer", "budget_owner": "Budget owner",
               "supervisor": "Supervisor", "director": "Director"}
PACKET_TRIP_FIELDS = ("Employee ID", "Trip reference", "Trip revision", "Business purpose", "Client",
                      "Schedule coverage", "Alternatives considered", "Permit reference", "Permit revision")


def review_order(row):
    when = row["Decision time (UTC)"]
    roles = str(row["Review roles"] or "").splitlines()
    order = next((i for i, role in enumerate(CLAIM_ROLES) if role in roles), len(CLAIM_ROLES))
    return (not isinstance(when, datetime), when if isinstance(when, datetime) else datetime.max, order)


def review_packets(rows):
    packets, conflicts = {}, set()
    for row in rows:
        key = row["Decision reference"]
        if packets.setdefault(key, row) != row:
            conflicts.add(key)
    return packets, conflicts


def conflicting_positions(row, history):
    roles = set(row["Review roles"].splitlines())
    return [r["Decision reference"] for r in history if r["Decision time (UTC)"] == row["Decision time (UTC)"]
            and r["Outcome"] != row["Outcome"] and roles.intersection(r["Review roles"].splitlines())]


def dependent_review_problem(row, packet, history):
    roles = str(row["Review roles"] or "").splitlines()
    when = row["Decision time (UTC)"]
    eligible = (prior for prior in history if prior["Decision time (UTC)"] <= when)
    positions = {}
    for prior in sorted(eligible, key=review_order):
        for role in prior["Review roles"].splitlines():
            positions[role] = prior["Outcome"]
    if "administration" not in roles and positions.get("administration") != "approve":
        return "Administration approval must precede the downstream review"
    if "director" in roles:
        if positions.get("budget_owner") != "approve":
            return "Director review requires a prior or equal-time budget-owner approval"
        if not str(packet["Budget owner position"] or "").strip():
            return "Director packet lacks the budget owner's position"
    return None


def _review_problem(row, packet, claim, trip, person, sheets, snapshot, source, batch, history,
                    register_version, cancellations):
    roles = str(row["Review roles"] or "").splitlines()
    combined_allowed = set(roles) == {"budget_owner", "supervisor"}
    if not (len(roles) == 1 or len(roles) == 2 and combined_allowed):
        return "Review roles are missing or cannot be combined"
    if any(role not in CLAIM_ROLES or row["Reviewer"] != person[CLAIM_ROLES[role]] for role in roles):
        return "Reviewer does not match the directory role holder"
    if row["Subject type"] != "claim" or row["Subject reference"] != claim["claim_id"]:
        return "Decision subject does not match the current claim"
    if row["Revision"] != claim["revision"] or packet["Trip revision"] != claim["trip_revision"]:
        return "Decision or packet revision does not match the current claim and trip"
    mismatched = [name for name in PACKET_TRIP_FIELDS if packet[name] != trip[name]]
    if mismatched:
        return "Review packet disagrees with current trip facts: " + ", ".join(mismatched)
    budget_ids = {item["Ledger reference"] for item in sheets["Budget"]
                  if all(item[key] == person[key] for key in ("Department", "Project", "Budget period"))}
    if set(str(packet["Expense references"] or "").splitlines()) != {line["cost_id"] for line in claim["lines"]}:
        return "Review packet expense references do not match the current claim costs"
    if set(str(packet["Budget record references"] or "").splitlines()) != budget_ids:
        return "Review packet budget references do not match the employee ledger"
    if packet["Policy revision"] != source["source_version"]:
        return "Review packet does not identify the current policy revision"
    required_sources = {source["source_version"], register_version, "DW-D-2"}
    actual_sources = set(str(row["Source revisions"] or "").splitlines())
    if actual_sources != required_sources:
        missing_sources = required_sources - actual_sources
        extra_sources = actual_sources - required_sources
        detail = (["missing " + ", ".join(sorted(missing_sources))] if missing_sources else [])
        detail += (["unexpected " + ", ".join(sorted(extra_sources))] if extra_sources else [])
        return "Review decision source revisions must match exactly: " + "; ".join(detail)
    if packet["Reviewed estimate (EUR)"] is not None:
        return "Claim review packet contains permit-only Reviewed estimate, not a reviewed claim amount"
    outcome = row["Outcome"]
    if outcome not in ("approve", "return", "reject"):
        return "Review outcome is invalid"
    if outcome == "return" and not str(row["Repair requested"] or "").strip():
        return "Returned review lacks a concrete repair request"
    if not str(row["Reason"] or "").strip():
        return "Review decision lacks its reason"
    if not within_case_clock(row["Decision time (UTC)"], source):
        return "Review decision is outside the case clock"
    accepted = {proposal["request_id"]: proposal.get("acceptance_event_id")
                for proposal in snapshot.get("payment_proposals", [])
                if proposal["claim_id"] == claim["claim_id"]
                and proposal["revision"] == claim["revision"] and proposal["status"] == "accepted"}
    decision_time = row["Decision time (UTC)"].replace(tzinfo=timezone.utc)
    admitted_events = set(snapshot.get("admitted_event_ids", []))
    if any(event["Activity type"] == "accepted"
           and accepted.get(event["Request reference"]) == event["Activity reference"]
           and event["Arrival batch"] <= batch and event["Activity reference"] in admitted_events
           and isinstance(event["Activity time (UTC)"], datetime)
           and event["Activity time (UTC)"].replace(tzinfo=timezone.utc) <= decision_time
           for event in sheets["Finance activity"]):
        return "Review decision occurred after Finance accepted this claim revision"
    dependency = dependent_review_problem(row, packet, history)
    if dependency:
        return dependency
    return packet_issue(row, packet, trip, claim, cancellations,
                        register_version, source["case_clock"])


def decision_payload_fingerprint(row):
    payload = {key: (value.isoformat() if isinstance(value, (datetime, date)) else value)
               for key, value in row.items() if key != "Arrival batch"}
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode()
    return hashlib.sha256(encoded).hexdigest()


def admit_claim_reviews(snapshot, sheets, source, batch, issues, *, arriving=None):
    """Admit source-bound claim decisions arriving in one batch, preserving rejected replies."""
    from review_context import record_decision_evidence

    claims = {claim["claim_id"]: claim for claim in snapshot["claims"]}
    trips = {trip["Trip reference"]: trip for trip in sheets["Trips"]}
    people = {person["Employee ID"]: person for person in sheets["People"]}
    packets, conflicting_packets = review_packets(sheets["Review packets"])
    arrivals = arriving if arriving is not None else sheets["Review ledger"]
    rows = [row for row in arrivals
            if ((row["Subject type"] == "claim" or row["Subject reference"] in claims)
                and (arriving is not None or row["Arrival batch"] == batch))]
    rows.sort(key=review_order)
    register = next(item for item in source["files"] if item["source_id"] == "registers")
    register_version = register.get("version") or register.get("business_version")
    admitted = canonical_claim_decisions(sheets, snapshot, batch)
    history = {cid: [admitted[d] for d in claim["decision_ids"] if d in admitted and d not in issues]
               for cid, claim in claims.items()}
    admitted_ids = set(admitted)
    admitted_fingerprints = {key: decision_payload_fingerprint(row) for key, row in admitted.items()}
    payloads = {}
    for row in rows:
        decision_id = row["Decision reference"]
        claim = claims.get(row["Subject reference"])
        packet = packets.get(decision_id)
        problem = "Conflicting review packets for this decision" if decision_id in conflicting_packets else None
        fingerprint = decision_payload_fingerprint(row)
        prior_fingerprint = admitted_fingerprints.get(decision_id)
        if ((decision_id in payloads and payloads[decision_id] != fingerprint)
                or (prior_fingerprint and prior_fingerprint != fingerprint)):
            problem = "Conflicting decision payload under an already observed reference"
        payloads.setdefault(decision_id, fingerprint)
        if decision_id in admitted_ids:
            if problem:
                issues[decision_id] = dict(record_id=decision_id, reason=problem,
                    owner="Travel Administration", resolution_needed="Resolve the conflicting review delivery",
                    claim_id=admitted.get(decision_id, row)["Subject reference"])
            continue
        trip = trips.get(claim["trip_id"]) if claim else None
        person = people.get(trip["Employee ID"]) if trip else None
        if not problem:
            problem = "Decision or packet lacks a current claim" if not (claim and packet and trip and person) else None
        if not problem:
            prerequisites = history[claim["claim_id"]]
            if snapshot.get("cancellation_reconciliation") == "request-bound":
                references = packet["Travel cancellation references"]
                prerequisites = [prior for prior in prerequisites if
                                 packets[prior["Decision reference"]]["Travel cancellation references"] == references]
            problem = _review_problem(row, packet, claim, trip, person, sheets, snapshot, source, batch,
                                      prerequisites, register_version,
                                      snapshot.get("travel_cancellations", []))
        conflicts = []
        if not problem:
            conflicts = conflicting_positions(row, history[claim["claim_id"]])
            if conflicts:
                problem = "Conflicting outcomes for the same role at the same decision time: " + ", ".join(conflicts)
        if problem:
            issues[decision_id] = dict(record_id=decision_id, reason=problem,
                owner="Travel Administration", resolution_needed="Verify current subject, revision, authority and packet",
                claim_id=claim["claim_id"] if claim else row["Subject reference"])
            if conflicts:
                issues[decision_id]["conflicting_decision_ids"] = conflicts
            continue
        claim["decision_ids"].append(decision_id)
        record_decision_evidence(
            claim, row,
            followup_interview=snapshot.get("cancellation_reconciliation") == "request-bound",
        )
        evidence = claim["decision_evidence"][-1]
        evidence.update(decision_payload_fingerprint=fingerprint,
                        review_roles=str(row["Review roles"] or "").splitlines(),
                        reviewer=row["Reviewer"], decision_time_utc=row["Decision time (UTC)"].isoformat(),
                        outcome=row["Outcome"])
        roles = str(row["Review roles"]).splitlines()
        history[claim["claim_id"]].append(row)
        if row["Outcome"] == "return":
            claim.update(status="held", next_owner=person[CLAIM_ROLES[roles[0]]],
                         reason=f"Returned by {row['Review roles']}: {row['Repair requested']}")
            claim["return_review"] = dict(decision_id=decision_id, reason=row["Reason"],
                repair_requested=row["Repair requested"], role=row["Review roles"],
                owner=claim["next_owner"], source_id="registers")
        elif row["Outcome"] == "reject":
            claim.update(status="rejected", next_owner=None,
                         reason=f"Rejected by {row['Review roles']}: {row['Reason']}")
        else:
            issues.pop(decision_id, None)
        admitted_ids.add(decision_id)
        admitted[decision_id] = row
    return snapshot


def canonical_claim_decisions(sheets, snapshot, batch):
    """Return the admitted native payload for each current claim decision reference."""
    claim_ids = {decision_id for claim in snapshot["claims"] for decision_id in claim["decision_ids"]}
    fingerprints = {item["decision_id"]: item.get("decision_payload_fingerprint")
                    for claim in snapshot["claims"] for item in claim.get("decision_evidence", [])}
    if snapshot.get("cancellation_reconciliation") == "request-bound":
        for claim in snapshot["claims"]:
            for version in [claim, *claim.get("revision_history", [])]:
                for item in version.get("decision_evidence", []):
                    claim_ids.add(item["decision_id"])
                    fingerprints[item["decision_id"]] = item.get("decision_payload_fingerprint")
    canonical = {}
    for row in sorted((row for row in sheets["Review ledger"]
                       if row["Subject type"] == "claim" and row["Arrival batch"] <= batch),
                      key=lambda row: row["Arrival batch"]):
        decision_id = row["Decision reference"]
        if decision_id not in claim_ids or decision_id in canonical:
            continue
        fingerprint = decision_payload_fingerprint(row)
        if fingerprints.get(decision_id) == fingerprint or not fingerprints.get(decision_id):
            canonical[decision_id] = row
    return canonical


def packet_issue(row, packet, trip, claim, cancellations, register_version, case_clock):
    for field in ("Business purpose", "Client", "Schedule coverage", "Alternatives considered",
                  "Permit reference", "Permit revision"):
        if packet[field] != trip[field]:
            return f"Review packet disagrees with Trips on {field}"
    if register_version not in str(row["Source revisions"] or "").splitlines():
        return "Review decision does not identify the current register revision"
    when = row["Decision time (UTC)"]
    if not isinstance(when, datetime):
        return "Review decision time is missing or invalid"
    day = when.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(case_clock["timezone"])).date()
    if not date.fromisoformat(claim["submitted_date"]) <= day <= date.fromisoformat(case_clock["date"]):
        return "Review decision falls outside the revision's submission and case dates"
    review_time = when.replace(tzinfo=timezone.utc)
    confirmed_at_review = {c["cancellation_id"] for c in cancellations if
                           (c["trip_id"], c["trip_revision"]) == (claim["trip_id"], claim["trip_revision"])
                           and c["confirmed_at"]
                           and datetime.fromisoformat(c["confirmed_at"].replace("Z", "+00:00")) <= review_time}
    if set(str(packet["Travel cancellation references"] or "").splitlines()) != confirmed_at_review:
        return "Review packet disagrees with the confirmed cancellations at the decision time"
    return None


def disposition_covers_cost(exception, cost_id, cancellation_id):
    covered = {item.strip().lower().replace(" ", "_")
               for item in str(exception.get("covered_issues") or "").splitlines()}
    return (exception.get("cancellation_id") == cancellation_id and exception.get("cost_id") == cost_id
            and "travel_cancellation" in covered and bool(str(exception.get("reason") or "").strip()))


def _bound_disposition_covers_cost(claim, line, exception, cancellation_id):
    if not disposition_covers_cost(exception, line["cost_id"], cancellation_id):
        return False
    evidence = line.get("exception_evidence") or {}
    return (evidence.get("claim_id") == claim["claim_id"]
            and evidence.get("revision") == claim["revision"]
            and evidence.get("cost_id") == line["cost_id"]
            and evidence.get("actor") == exception.get("officer")
            and evidence.get("cancellation_id") == cancellation_id
            and "travel_cancellation" in evidence.get("resolved_findings", []))


def cancellation_costs_covered(claim, cancellation_id, *, request_bound=False):
    lines = [line for line in claim["lines"] if line["status"] != "excluded"]
    exception = claim.get("finance_exception") or {}
    if not lines or not all(disposition_covers_cost(exception, line["cost_id"], cancellation_id)
                            for line in lines):
        return False
    if not request_bound:
        return True
    return all(_bound_disposition_covers_cost(claim, line, exception, cancellation_id) for line in lines)


def record_cancellation_findings(snapshot, sheets, timezone_name):
    """Retain the original finding on costs with settled employee payment evidence."""
    request_bound = snapshot.get("cancellation_reconciliation") == "request-bound"
    employees = {t["Trip reference"]: t["Employee ID"] for t in sheets["Trips"]}
    people = {p["Employee ID"]: p for p in sheets.get("People", [])}
    payments = {(p["Employee ID"], p["Trip reference"], p["Expense reference"]): p for p in sheets["Merchant payments"]
                if p["Payment status"] == "settled" and p["Paid date"]}
    for cancellation in snapshot["travel_cancellations"]:
        if cancellation["status"] != "confirmed":
            continue
        local_day = datetime.fromisoformat(cancellation["confirmed_at"].replace("Z", "+00:00")).astimezone(
            ZoneInfo(timezone_name)).date()
        for claim in snapshot["claims"]:
            if (claim["trip_id"], claim["trip_revision"]) != (cancellation["trip_id"], cancellation["trip_revision"]):
                continue
            exception = claim.get("finance_exception") or {}
            claim_changed = False
            for line in claim["lines"]:
                if request_bound and line["status"] == "excluded":
                    continue
                payment = payments.get((employees[claim["trip_id"]], claim["trip_id"], line["cost_id"]))
                if request_bound:
                    transaction_ids = line.get("merchant_transaction_ids", [])
                    if len(transaction_ids) != 1 or not line.get("paid_date"):
                        continue
                    merchant_id = transaction_ids[0]
                elif "merchant_transaction_ids" in line:
                    if not line.get("paid_date") or date.fromisoformat(line["paid_date"]) >= local_day:
                        continue
                    merchant_id, = line["merchant_transaction_ids"]
                elif payment and payment["Paid date"].date() < local_day:
                    merchant_id = payment["Transaction reference"]
                else:
                    continue
                cancellation_id = cancellation["cancellation_id"]
                findings = line.setdefault("cancellation_findings", {})
                covered = (_bound_disposition_covers_cost(claim, line, exception, cancellation_id)
                           if request_bound else
                           disposition_covers_cost(exception, line["cost_id"], cancellation_id))
                finding = dict(finding="travel_cancellation", trip_revision=cancellation["trip_revision"],
                    confirmation_event_id=cancellation["admitted_cancellation_event_ids"][-1],
                    merchant_payment_id=merchant_id,
                    disposition_page=exception.get("source_page") if covered else None)
                if request_bound:
                    paid_day = date.fromisoformat(line["paid_date"])
                    order = ("before_confirmation" if paid_day < local_day else
                             "after_confirmation" if paid_day > local_day else "unknown")
                    if order != "before_confirmation":
                        finding["payment_order"] = order
                        reason = ("Payment and cancellation order is unknown from date-only proof"
                                  if order == "unknown" else
                                  "Payment occurred after travel cancellation confirmation")
                    elif not covered:
                        reason = "Travel cancellation lacks a cost, revision and actor bound Finance disposition"
                    else:
                        reason = None
                    if reason:
                        person = people.get(employees[claim["trip_id"]], {})
                        owner = person.get("Finance officer") or "Finance"
                        finding.update(owner=owner, hold_reason=reason)
                        prior_amount = findings.get(cancellation_id, {}).get("reviewed_before_hold_cents")
                        if line["allowed_cents"] is not None:
                            prior_amount = line["allowed_cents"]
                            claim_changed = True
                        finding["reviewed_before_hold_cents"] = prior_amount
                        line.update(status="unresolved", allowed_cents=None, owner=owner, reason=reason)
                        if reason not in line.setdefault("findings", []):
                            line["findings"].append(reason)
                findings[cancellation_id] = finding
            if request_bound and claim_changed:
                amounts = [line["allowed_cents"] for line in claim["lines"]]
                claim["allowed_cents"] = sum(amounts) if None not in amounts else None
                claim["balance_cents"] = (claim["allowed_cents"] - claim["paid_cents"]
                                           if claim["allowed_cents"] is not None else None)
                if claim["allowed_cents"] is None:
                    claim["authorized_cents"] = None
