"""Record the current human review basis and actionable returns in a batch snapshot."""


ROLE_COLUMNS = {"administration": "Administration reviewer", "budget_owner": "Budget owner",
                "supervisor": "Supervisor", "director": "Director"}


def record_review_context(snapshot, sheets):
    ledger = {r["Decision reference"]: r for r in sheets["Review ledger"]}
    packets = {r["Decision reference"]: r for r in sheets["Review packets"]}
    trips = {r["Trip reference"]: r for r in sheets["Trips"]}
    people = {r["Employee ID"]: r for r in sheets["People"]}
    issues = {r["record_id"]: r for r in snapshot["issues"]}
    for claim in snapshot["claims"]:
        active = [c for c in snapshot["travel_cancellations"] if
                  (c["trip_id"], c["trip_revision"]) == (claim["trip_id"], claim["trip_revision"])]
        cancellation_ids = {c["cancellation_id"] for c in active if c["status"] == "confirmed"}
        person = people[trips[claim["trip_id"]]["Employee ID"]]
        current = {}
        for decision_id in sorted(claim["decision_ids"], key=lambda d: ledger[d]["Decision time (UTC)"]):
            row = ledger[decision_id]
            for role in row["Review roles"].splitlines():
                current[role] = row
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
            cancellation_ok = all(c["status"] == "confirmed" and
                                  c["cancellation_id"] == exception.get("cancellation_id")
                                  and "travel_cancellation" in covered for c in active)
            if not missing and permit_ok and cancellation_ok:
                claim["authorized_cents"] = claim["allowed_cents"]
        if action:
            key = f"claim-{claim['claim_id']}-r{claim['revision']}"
            issues[key] = dict(record_id=key, reason=claim["reason"], owner=claim["next_owner"],
                               resolution_needed=action)
    snapshot["issues"] = list(issues.values())
