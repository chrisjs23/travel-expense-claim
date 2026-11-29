"""Prepare local requests from visible claim evidence before admitting Finance acceptance."""

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

from review_context import record_review_context


def prepare_proposals(snapshot, sheets, batch):
    """Keep local proposal history separate from actual Finance commitments."""
    # Review current claim facts without modifying the sealed financial state.
    context = dict(batch_id=batch, claims=[dict(c) for c in snapshot["claims"]], issues=snapshot["issues"],
                   permit_reviews=snapshot["permit_reviews"], travel_cancellations=snapshot["travel_cancellations"],
                   revision_review=snapshot.get("revision_review"), admission_rules=snapshot.get("admission_rules"),
                   cancellation_reconciliation=snapshot.get("cancellation_reconciliation"))
    record_review_context(context, sheets)
    trips = {t["Trip reference"]: t for t in sheets["Trips"]}
    people = {p["Employee ID"]: p for p in sheets["People"]}
    ledger = {d["Decision reference"]: d for d in sheets["Review ledger"]}
    proposals = snapshot["payment_proposals"]
    previous = {p["claim_id"]: p for p in proposals}
    blocked = {issue.get("claim_id") for issue in snapshot["issues"]}
    committed = {r["claim_id"] for r in snapshot["requests"] if r["status"] != "cancelled"}
    for claim in context["claims"]:
        cid = claim["claim_id"]
        amount = claim["authorized_cents"]
        old = previous.get(cid)
        eligible = (amount is not None and amount > 0 and cid not in blocked and cid not in committed
                    and claim["paid_cents"] == 0 and not any(line["status"] == "unresolved" for line in claim["lines"]))
        trip = trips[claim["trip_id"]]
        cost_amounts = {line["cost_id"]: line["allowed_cents"] for line in claim["lines"]
                        if line["allowed_cents"]}
        payee = people[trip["Employee ID"]]["Payee ID"]
        basis = dict(claim_id=cid, revision=claim["revision"], trip_id=claim["trip_id"],
                     trip_revision=claim["trip_revision"], cost_ids=list(cost_amounts), amount_cents=amount,
                     payee=payee, currency="EUR", decision_ids=claim["decision_ids"].copy())
        if snapshot.get("cancellation_reconciliation") == "request-bound":
            basis.update(permit_id=trip["Permit reference"], permit_revision=trip["Permit revision"])
        if snapshot.get("line_eligibility") == "cost-scoped":
            basis["cost_amounts_cents"] = cost_amounts
        if snapshot.get("intake_workpaper") or snapshot.get("line_eligibility") == "cost-scoped":
            basis["employee_id"] = trip["Employee ID"]
        if snapshot.get("intake_workpaper"):
            basis["finance_officer"] = people[trip["Employee ID"]]["Finance officer"]
        if old and old["status"] == "accepted" and old["revision"] == claim["revision"]:
            continue
        if old and old["status"] in ("proposed", "held"):
            if old["revision"] == claim["revision"] and not eligible:
                old["status"] = "held"
                continue
            if eligible and all(old[key] == value for key, value in basis.items()):
                old["status"] = "proposed"
                continue
            old["status"] = "superseded"
        if not eligible:
            continue
        request_id = f"REQ-{cid}"
        if old:
            request_id = f"{request_id}-r{claim['revision']}"
            used = {p["request_id"] for p in proposals}
            sequence = 2
            while request_id in used:
                request_id = f"REQ-{cid}-r{claim['revision']}-{sequence}"
                sequence += 1
        decisions = claim["decision_ids"]
        proposals.append(dict(basis, request_id=request_id, prepared_in=batch,
                              latest_review_at=max(ledger[d]["Decision time (UTC)"] for d in decisions).isoformat() + "Z",
                              status="proposed", acceptance_event_id=None))


def accept_proposal(proposals, row, person):
    """Return the Finance commitment only for an exact match to an open local proposal."""
    proposal = next((p for p in proposals if p["request_id"] == row["Request reference"]), None)
    if not proposal or proposal["status"] != "proposed" or not person:
        return None
    try:
        amount = Decimal(str(row["Obligation (EUR)"])) * 100
    except InvalidOperation:
        return None
    when = row["Activity time (UTC)"]
    if (row["Activity type"] != "accepted" or row["Claim reference"] != proposal["claim_id"]
            or row["Payee ID"] != proposal["payee"] or row["Currency"] != proposal["currency"]
            or row["Finance officer"] != proposal.get("finance_officer", person["Finance officer"])
            or (proposal.get("employee_id") and person.get("Employee ID") != proposal["employee_id"])
            or row["Amount (EUR)"] is not None
            or not amount.is_finite() or amount != proposal["amount_cents"] or not when
            or when.replace(tzinfo=timezone.utc) < datetime.fromisoformat(
                proposal["latest_review_at"].replace("Z", "+00:00"))):
        return None
    proposal.update(status="accepted", acceptance_event_id=row["Activity reference"])
    request = {key: proposal[key] for key in ("request_id", "claim_id", "revision", "amount_cents",
                                              "payee", "currency", "status", "decision_ids")}
    for key in ("employee_id", "finance_officer"):
        if key in proposal:
            request[key] = proposal[key]
    return request
