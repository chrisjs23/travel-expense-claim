"""Record the current human review basis and actionable returns in a batch snapshot."""


from handoff_money import record_authorized_balances
from revision_review import cancellation_costs_covered, canonical_claim_decisions


ROLE_COLUMNS = {"administration": "Administration reviewer", "budget_owner": "Budget owner",
                "supervisor": "Supervisor", "director": "Director"}


def record_decision_evidence(claim, row, *, followup_interview=False):
    """Retain decision provenance separately from locally calculated entitlement."""
    claim.setdefault("decision_evidence", []).append(dict(
        decision_id=row["Decision reference"],
        source_revisions=str(row["Source revisions"] or "").splitlines(),
        revision=int(row["Revision"]),
        locally_calculated_entitlement_cents=claim["allowed_cents"],
        local_amount_basis="Calculated from current line evidence and applicable policy",
        reviewer_claim_amount_cents=None,
        reviewer_claim_amount_basis=(
            "Not recorded in the retained packet for this claim. The lead identifies the Review packets in the Decisions workbook as the source for the reviewed EUR amount and calculation basis."
            if followup_interview else "Not recorded in the native claim review packet"
        ),
    ))
    if followup_interview:
        claim["decision_evidence"][-1]["reviewer_claim_amount_source"] = (
            "interviews/project-d-travel-expense-claim-20261129-0428.md#L283-L295"
        )


def current_role_decisions(decision_ids, ledger):
    current = {}
    for row in sorted((ledger[d] for d in decision_ids), key=lambda r: r["Decision time (UTC)"]):
        for role in row["Review roles"].splitlines():
            current[role] = row
    return current


def record_review_context(snapshot, sheets):
    ledger = {r["Decision reference"]: r for r in sheets["Review ledger"]}
    packets = {r["Decision reference"]: r for r in sheets["Review packets"]}
    trips = {r["Trip reference"]: r for r in sheets["Trips"]}
    people = {r["Employee ID"]: r for r in sheets["People"]}
    issues = {r["record_id"]: r for r in snapshot["issues"]}
    arrival_rules = snapshot.get("admission_rules") == "arrival-v1"
    disputed = set(issues)
    if arrival_rules:
        for item in issues.values():
            disputed.update(item.get("conflicting_decision_ids", []))
        batch = int(snapshot["batch_id"].removeprefix("batch-"))
        ledger = canonical_claim_decisions(sheets, snapshot, batch)
    for claim in snapshot["claims"]:
        active = [c for c in snapshot["travel_cancellations"] if
                  (c["trip_id"], c["trip_revision"]) == (claim["trip_id"], claim["trip_revision"])]
        cancellation_ids = {c["cancellation_id"] for c in active if c["status"] == "confirmed"}
        person = people[trips[claim["trip_id"]]["Employee ID"]]
        decision_ids = claim["decision_ids"]
        if arrival_rules:
            # A conflicting replay remains owned and cannot use the first payload
            # to establish an approval while its reference is under resolution.
            decision_ids = [decision_id for decision_id in decision_ids
                            if decision_id in ledger and decision_id not in disputed]
        current = current_role_decisions(decision_ids, ledger)
        required = ["administration", "budget_owner", "supervisor"]
        if (claim["allowed_cents"] or 0) > 100000:
            required.append("director")
        missing = []
        for role in required:
            row = current.get(role)
            if row is None or row["Outcome"] != "approve":
                missing.append(role)
                continue
            packet = packets[row["Decision reference"]]
            if not cancellation_ids.issubset(str(packet["Travel cancellation references"] or "").splitlines()):
                missing.append(role)
        returned = next((r for r in current.values() if r["Outcome"] == "return"), None)
        claim.pop("return_review", None)
        claim["missing_review_roles"] = []
        claim["authorized_cents"] = None
        status = claim["status"]
        if status in ("closed-no-payment", "withdrawn", "rejected"):
            claim["authorized_cents"] = 0
            continue
        action = None
        if returned:
            action = returned["Repair requested"] or returned["Reason"]
            owner = person["Employee ID"] if "trip evidence" in action.lower() else returned["Reviewer"]
            claim["return_review"] = dict(decision_id=returned["Decision reference"], reason=returned["Reason"],
                                          repair_requested=action, role=returned["Review roles"], owner=owner,
                                          source_id="registers")
            claim.update(status="held", reason=f"Returned by {returned['Review roles']}: {returned['Reason']}",
                         next_owner=owner)
        elif claim["allowed_cents"] is not None:
            claim["missing_review_roles"] = missing
            if status == "held" and len(missing) == 1 and claim["reason"].startswith("Required current claim approval"):
                role = missing[0]
                action = f"Obtain current {role} decision for this claim revision"
                claim.update(reason=action, next_owner=person[ROLE_COLUMNS[role]])
            permit = snapshot["permit_reviews"].get(claim["trip_id"], {})
            exception = claim.get("finance_exception") or {}
            covered = str(exception.get("covered_issues") or "").lower().replace(" ", "_")
            permit_ok = not permit.get("finding") or (permit["finding"] in covered and
                {line["cost_id"] for line in claim["lines"] if line["allowed_cents"] != 0} == {exception.get("cost_id")})
            if snapshot.get("revision_review") == "full":
                cancellation_ok = all(c["status"] == "confirmed" and
                                      cancellation_costs_covered(claim, c["cancellation_id"],
                                          request_bound=snapshot.get("cancellation_reconciliation") == "request-bound")
                                      for c in active)
            else:
                cancellation_ok = all(c["status"] == "confirmed" and
                                      c["cancellation_id"] == exception.get("cancellation_id")
                                      and "travel_cancellation" in covered for c in active)
            if not missing and permit_ok and cancellation_ok:
                claim["authorized_cents"] = claim["allowed_cents"]
        if action:
            key = f"claim-{claim['claim_id']}-r{claim['revision']}"
            issues[key] = dict(record_id=key, reason=claim["reason"], owner=claim["next_owner"],
                               resolution_needed=action)
    for proposal in snapshot.get("payment_proposals", []):
        if proposal["status"] == "proposed":
            claim = next(c for c in snapshot["claims"] if c["claim_id"] == proposal["claim_id"])
            if claim["revision"] == proposal["revision"] and claim["status"] == "ready":
                claim.update(next_owner="Travel Administration",
                             reason=f"Local proposal {proposal['request_id']} prepared; Finance acceptance pending")
    snapshot["issues"] = list(issues.values())
    if snapshot.get("balance_basis") == "current-authorization":
        record_authorized_balances(snapshot, sheets)
