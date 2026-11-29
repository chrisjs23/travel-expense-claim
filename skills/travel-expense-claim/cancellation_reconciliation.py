"""Reconcile a confirmed travel cancellation against the original accepted request basis."""

from datetime import datetime, timezone

from batch1 import cents
from review_context import record_review_context
from revision_review import cancellation_costs_covered


def same_trip(item, process):
    return (item["trip_id"], item["trip_revision"]) == (process["trip_id"], process["trip_revision"])


def cancellations_through(processes, cutoff):
    if cutoff is None:
        return list(processes)
    when = cutoff.replace(tzinfo=timezone.utc)
    visible = []
    for item in processes:
        if datetime.fromisoformat(item["requested_at"].replace("Z", "+00:00")) > when:
            continue
        confirmed = item["confirmed_at"]
        if confirmed and datetime.fromisoformat(confirmed.replace("Z", "+00:00")) > when:
            visible.append(dict(item, status="requested", confirmed_at=None, effective_at=None))
        else:
            visible.append(item)
    return visible


def travel_states(trips, processes):
    states = {}
    for trip in trips:
        key = (trip["Trip reference"], trip["Trip revision"])
        states[key] = dict(trip_id=key[0], trip_revision=key[1], trip_status="active",
                           permit_id=trip["Permit reference"], permit_revision=trip["Permit revision"],
                           permit_status="active" if trip["Permit reference"] else None)
    for process in processes:
        state = states[process["trip_id"], process["trip_revision"]]
        status = "cancelled" if process["status"] == "confirmed" else "cancellation-requested"
        if process["target_type"] == "trip" and state["trip_status"] != "cancelled":
            state["trip_status"] = status
        if state["permit_id"] and state["permit_status"] != "cancelled":
            state["permit_status"] = status
    return list(states.values())


def archive_revision(claim, prior):
    """Keep the cost and authority as observed immediately before a material revision."""
    fields = ("revision", "trip_id", "trip_revision", "lines", "allowed_cents", "authorized_cents",
              "decision_ids", "superseded_decision_ids", "decision_evidence", "finance_exception", "update_source")
    previous = {key: prior[key] for key in fields if key in prior}
    claim["revision_history"] = [*prior.get("revision_history", []), previous]
    claim["superseded_decision_ids"] = list(dict.fromkeys(
        prior.get("superseded_decision_ids", []) + prior["decision_ids"]))


def retire_prior_reviews(snapshot, packets):
    """A reply remains evidence, but only cancellation-aware packets confer current authority."""
    confirmed = [p for p in snapshot["travel_cancellations"] if p["status"] == "confirmed"]
    for claim in snapshot["claims"]:
        required = {p["cancellation_id"] for p in confirmed if same_trip(claim, p)}
        if not required:
            continue
        for decision in claim["decision_ids"].copy():
            reviewed = str(packets[decision]["Travel cancellation references"] or "").splitlines()
            if not required.issubset(reviewed):
                claim["decision_ids"].remove(decision)
                claim.setdefault("superseded_decision_ids", []).append(decision)


def request_finance(proposal, request, rows, paid):
    event_ids = [row["Activity reference"] for row in rows]
    ids = {kind: [row["Activity reference"] for row in rows if row["Activity type"] == kind]
           for kind in ("settled", "refund", "resolution")}
    acceptance = next(row for row in rows if row["Activity reference"] == proposal["acceptance_event_id"])
    obligation = 0 if request["status"] == "cancelled" else request["amount_cents"]

    return dict(request_id=request["request_id"], claim_id=proposal["claim_id"], revision=proposal["revision"],
                trip_id=proposal["trip_id"], trip_revision=proposal["trip_revision"],
                permit_id=proposal["permit_id"], permit_revision=proposal["permit_revision"],
                cost_ids=proposal["cost_ids"], decision_ids=proposal["decision_ids"],
                acceptance_id=proposal["acceptance_event_id"],
                accepted_at=acceptance["Activity time (UTC)"].isoformat() + "Z",
                accepted_cents=proposal["amount_cents"], obligation_cents=obligation,
                outstanding_cents=max(obligation - paid, 0), net_paid_cents=paid,
                event_ids=event_ids, transfer_ids=ids["settled"], refund_ids=ids["refund"],
                refund_links=[dict(refund_id=row["Activity reference"], transfer_id=row["Original activity reference"],
                                   amount_cents=cents(row["Amount (EUR)"])) for row in rows if row["Activity type"] == "refund"],
                resolution_event_ids=ids["resolution"], finance_dispositions=request.get("finance_dispositions", []),
                source_id="registers")


def reconcile_cancellations(snapshot, sheets, batch, issues, finance_rows, paid_by_request):
    processes = snapshot["travel_cancellations"]
    if not processes:
        return
    requests = {r["request_id"]: r for r in snapshot["requests"]}
    events = {}
    for event_id in snapshot["admitted_event_ids"]:
        row = finance_rows[event_id]
        events.setdefault(row["Request reference"], []).append(row)
    trips = {(t["Trip reference"], t["Trip revision"]): t for t in sheets["Trips"]}
    people = {p["Employee ID"]: p for p in sheets["People"]}
    context = dict(batch_id=f"batch-{batch}", claims=[dict(c) for c in snapshot["claims"]
                   if any(same_trip(c, p) for p in processes)], issues=list(issues.values()),
                   revision_review=snapshot["revision_review"], admission_rules=snapshot["admission_rules"],
                   cancellation_reconciliation=snapshot["cancellation_reconciliation"],
                   permit_reviews=snapshot["permit_reviews"], travel_cancellations=processes)
    record_review_context(context, sheets)
    for process in processes:
        process_id = process["cancellation_id"]
        matches = [p for p in snapshot["payment_proposals"] if p["status"] == "accepted" and same_trip(p, process)
                   and (process["target_type"] == "trip" or (p["permit_id"], p["permit_revision"]) ==
                        (process["permit_id"], process["permit_revision"]))]
        finances = []
        for proposal in matches:
            rid = proposal["request_id"]
            finances.append(request_finance(proposal, requests[rid], events[rid], paid_by_request.get(rid, 0)))
        process["request_finances"] = finances
        process["request_ids"] = [f["request_id"] for f in finances]
        cutoff = datetime.fromisoformat((process["confirmed_at"] or process["requested_at"]).removesuffix("Z"))
        process["original_request_ids"] = [f["request_id"] for f in finances
                                           if finance_rows[f["acceptance_id"]]["Activity time (UTC)"] <= cutoff]
        current = [c for c in context["claims"] if same_trip(c, process)]
        historical = [c for c in snapshot["claims"] if
                      any(same_trip(version, process) for version in c.get("revision_history", []))]
        affected = list(dict.fromkeys([*process["affected_claim_ids"],
                        *(item["claim_id"] for item in [*current, *historical, *finances])]))
        process["affected_claim_ids"] = affected
        trip = trips[process["trip_id"], process["trip_revision"]]
        owner = people[trip["Employee ID"]]["Finance officer"]
        process_issue = f"cancellation-{process_id}-costs"
        if process["status"] != "confirmed":
            if affected or trip["First commitment date"]:
                process.update(financial_status="unresolved", issue_record_ids=[process_issue])
                issues[process_issue] = dict(record_id=process_issue, reason="Cancellation affects costs or commitments",
                    owner=owner, resolution_needed="Obtain supervisor confirmation and review affected costs",
                    cancellation_id=process_id)
            continue
        process["awaiting_settlement"] = False
        if not affected and not finances and not trip["First commitment date"]:
            process.update(financial_status="no-financial-effect", next_owner=None)
            continue
        blocking = any(i.get("claim_id") in affected or i.get("request_id") in process["request_ids"]
                       or i.get("cancellation_id") == process_id for key, i in issues.items() if key != process_issue)
        basis = {c["claim_id"]: c for c in current}
        reviewed = bool(affected) and all(cid in basis and basis[cid]["authorized_cents"] is not None
                        and basis[cid]["decision_ids"]
                        and cancellation_costs_covered(basis[cid], process_id, request_bound=True)
                        for cid in affected)
        matches_basis = reviewed and all(sum(f["obligation_cents"] for f in finances if f["claim_id"] == cid)
                                         == basis[cid]["authorized_cents"] for cid in affected)
        original_resolved = True
        for rid in process["original_request_ids"]:
            request = requests[rid]
            claim = basis.get(request["claim_id"])
            resolution = finance_rows.get(request.get("resolution_event_id"))
            if not (resolution and claim and request.get("resolution_revision") == claim["revision"]
                    and resolution["Activity time (UTC)"] >= cutoff):
                original_resolved = False
        cash_matches = all(f["net_paid_cents"] == f["obligation_cents"] for f in finances)
        if matches_basis and cash_matches and original_resolved and not blocking:
            process.update(financial_status="resolved", next_owner=None,
                           reason="Current cost disposition, claim reviews and reconciled request activity agree",
                           issue_record_ids=[])
            issues.pop(process_issue, None)
            continue
        awaiting = (matches_basis and original_resolved and not blocking and any(f["outstanding_cents"] for f in finances)
                    and all(f["net_paid_cents"] <= f["obligation_cents"] for f in finances))
        reason = ("Accepted request awaits confirmed settlement" if awaiting else
                  "Reconcile the original costs, current authority and admitted Finance activity")
        process.update(financial_status="unresolved", next_owner=owner, reason=reason,
                       issue_record_ids=[process_issue], awaiting_settlement=awaiting)
        issues[process_issue] = dict(record_id=process_issue, reason=reason, owner=owner,
                                     resolution_needed=reason, cancellation_id=process_id)
