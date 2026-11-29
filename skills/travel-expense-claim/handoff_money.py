"""Reconcile authorized claims and Finance requests for an operations handoff."""

from decimal import Decimal


AUTHORIZED_STATUSES = {"ready", "pending", "closed-reimbursed", "closed-no-payment"}


def _cents(value):
    return int((Decimal(str(value)) * 100).quantize(Decimal("1")))


def _request_payments(snapshot, sheets):
    admitted = set(snapshot.get("admitted_event_ids", []))
    activity = {}
    for row in sorted(sheets.get("Finance activity", []),
                      key=lambda item: item["Arrival batch"]):
        event_id = row["Activity reference"]
        if event_id in admitted:
            activity.setdefault(event_id, row)

    paid = {}
    for row in activity.values():
        if row["Activity type"] not in ("settled", "refund"):
            continue
        request_id = row["Request reference"]
        amount = _cents(row["Amount (EUR)"])
        if row["Activity type"] == "refund":
            amount = -amount
        paid[request_id] = paid.get(request_id, 0) + amount
    return paid


def payments_on_current_revision(snapshot, paid_by_request):
    """Group cash only where the original request or its Finance resolution binds this revision."""
    revisions = {claim["claim_id"]: claim["revision"] for claim in snapshot["claims"]}
    paid = {}
    for request in snapshot["requests"]:
        claim_id = request["claim_id"]
        revision = revisions[claim_id]
        if revision in (request["revision"], request.get("resolution_revision")):
            paid[claim_id] = paid.get(claim_id, 0) + paid_by_request.get(request["request_id"], 0)
    return paid


def record_authorized_balances(snapshot, sheets):
    paid = payments_on_current_revision(snapshot, _request_payments(snapshot, sheets))
    for claim in snapshot["claims"]:
        authorized = claim["authorized_cents"]
        claim["balance_cents"] = None if authorized is None else authorized - paid.get(claim["claim_id"], 0)


def handoff_totals(snapshot, sheets):
    """Return integer-cent totals and request-level outstanding reconciliation.

    Current snapshots may explicitly provide ``authorized_cents`` per claim.
    Older snapshots infer that basis only from a status that represents a
    fully approved claim. Held and otherwise unresolved entitlements are shown
    as estimates and excluded from authorized totals.
    """
    claims = {claim["claim_id"]: claim for claim in snapshot.get("claims", [])}
    authorized = {}
    held_estimates = 0
    for claim in claims.values():
        amount = claim.get("allowed_cents")
        if claim["status"] in ("rejected", "withdrawn"):
            amount = None
        elif "authorized_cents" in claim:
            amount = claim["authorized_cents"]
        elif claim["status"] in AUTHORIZED_STATUSES:
            amount = claim.get("allowed_cents")
        else:
            amount = None
        if amount is not None:
            authorized[claim["claim_id"]] = amount
        elif claim["status"] == "held" and claim.get("allowed_cents") is not None:
            held_estimates += claim["allowed_cents"]

    paid_by_request = _request_payments(snapshot, sheets)
    paid_by_claim = {}
    for request in snapshot.get("requests", []):
        paid_by_claim[request["claim_id"]] = (
            paid_by_claim.get(request["claim_id"], 0)
            + paid_by_request.get(request["request_id"], 0))

    authorized_cents = sum(authorized.values())
    applicable_paid = paid_by_claim
    if snapshot.get("balance_basis") == "current-authorization":
        applicable_paid = payments_on_current_revision(snapshot, paid_by_request)
    paid_cents = sum(applicable_paid.get(claim_id, 0) for claim_id in authorized)
    total_paid = sum(paid_by_claim.values())
    accepted_cents = 0
    outstanding_cents = 0
    outstanding_requests = []
    for request in snapshot.get("requests", []):
        if request["status"] == "cancelled":
            continue
        amount = request["amount_cents"]
        paid = paid_by_request.get(request["request_id"], 0)
        accepted_cents += amount
        balance = max(amount - paid, 0)
        outstanding_cents += balance
        if balance:
            outstanding_requests.append({
                "request_id": request["request_id"],
                "claim_id": request["claim_id"],
                "revision": request["revision"],
                "accepted_cents": amount,
                "net_paid_cents": paid,
                "outstanding_cents": balance,
            })

    totals = {
        "authorized_cents": authorized_cents,
        "paid_cents": paid_cents,
        "difference_cents": authorized_cents - paid_cents,
        "paid_without_current_authority_cents": total_paid - paid_cents,
        "held_estimate_cents": held_estimates,
        "accepted_cents": accepted_cents,
        "outstanding_accepted_cents": outstanding_cents,
        "outstanding_requests": outstanding_requests,
    }
    if snapshot.get("operational_handoff") == "case-actions-v1":
        # Separate operational handoff measures from historical reconciliation
        # totals. A known held amount is an entitlement estimate, not payable.
        payable = 0
        unknown_claims = []
        held_known = 0
        reconciled_cash = 0
        unreconciled_cash = 0
        for claim in claims.values():
            if claim.get("allowed_cents") is None:
                unknown_claims.append(claim)
            if claim.get("status") == "held" and claim.get("allowed_cents") is not None:
                held_known += claim["allowed_cents"]
            # Only an authorized status can be payable; an explicit null
            # authorization remains unknown and must not fall back to estimate.
            cid = claim["claim_id"]
            amount = authorized.get(cid)
            current_paid = applicable_paid.get(cid, 0)
            if amount is not None and claim["status"] in AUTHORIZED_STATUSES:
                payable += max(amount - current_paid, 0)
            matched = min(max(current_paid, 0), amount or 0)
            reconciled_cash += matched
            unreconciled_cash += max(paid_by_claim.get(cid, 0) - matched, 0)
        supported_unknown = sum(
            line.get("allowed_cents") or 0
            for claim in unknown_claims for line in claim.get("lines", [])
        )
        totals.update({
            "payable_cents": payable,
            "known_held_cents": held_known,
            "unknown_claim_totals": len(unknown_claims),
            "supported_within_unknown_cents": supported_unknown,
            "total_cash_cents": total_paid,
            "reconciled_cash_cents": reconciled_cash,
            "unreconciled_cash_cents": unreconciled_cash,
            "available_budget_cents": sum(
                row.get("available_cents", 0) for row in snapshot.get("budget_review", [])
            ),
        })
    return totals
