"""Revalue previously unresolved expenses against their native claim and payment facts."""

from datetime import date

from batch1 import original_claim_lines
from eligibility import review_line


FX_MISSING = "Exact Finance FX rate for employee payment date missing"


def _claim_basis(claim, employee_id, originals, updates):
    identity = (claim["claim_id"], claim["revision"], claim["trip_id"], claim["trip_revision"], employee_id)
    if claim.get("update_source"):
        for u in updates:
            if ((u["claim_id"], u["revision"], u["trip_id"], u["trip_revision"], u["employee_id"]) == identity
                    and u["page_number"] == claim["update_source"]["page"] and u["status"] == "submitted"):
                return {line["cost_id"]: line for line in u["lines"]}, u["finance_exception"]
    else:
        original = originals.get(claim["claim_id"])
        if original and (original["revision"], original["trip_id"], original["trip_revision"], original["employee"]) == identity[1:]:
            return original["lines"], None
    raise ValueError(f"No matching native claim basis for {claim['claim_id']} revision {claim['revision']}")


def recheck_fx(snapshot, sheets, receipts, updates, initial_claims_path, rate_row, binding):
    """Reapply monetary policy to every open FX finding covered by the admitted rate."""
    originals = original_claim_lines(initial_claims_path)
    trips = {(row["Trip reference"], row["Trip revision"]): row for row in sheets["Trips"]}
    people = {row["Employee ID"]: row for row in sheets["People"]}
    decisions = {row["Decision reference"]: row for row in sheets["Review ledger"]}
    affected = set()
    for claim in snapshot["claims"]:
        missing = [line for line in claim["lines"] if FX_MISSING in line.get("findings", [])]
        if claim["status"] != "held" or not missing:
            continue
        trip = trips[claim["trip_id"], claim["trip_revision"]]
        person = people[trip["Employee ID"]]
        costs, exception = _claim_basis(claim, person["Employee ID"], originals, updates)
        for line in missing:
            cost = costs[line["cost_id"]]
            if cost["currency"] != rate_row["Currency"]:
                continue
            payments = [p for p in sheets["Merchant payments"] if p["Expense reference"] == line["cost_id"]]
            if len(payments) != 1 or not payments[0]["Paid date"] or payments[0]["Paid date"].date() != rate_row["Rate date"].date():
                continue
            receipt = receipts.get(line["cost_id"])
            if not receipt or receipt["expense_reference"] != line["cost_id"]:
                continue
            facts = dict(cost, first_submitted_date=date.fromisoformat(line["first_submitted_date"]))
            checked = review_line(facts, trip, person, receipt, payments[0], sheets, line["source_ids"], exception)
            if any(problem in checked["findings"] for problem in
                   ("Claim, receipt and settled merchant proof do not match", FX_MISSING)):
                continue
            line.update(checked)
            line["fx_evidence"] = dict(reference=rate_row["Rate reference"], currency=facts["currency"],
                rate_date=rate_row["Rate date"].date().isoformat(), eur_per_unit=str(rate_row["EUR per currency unit"]),
                original_amount=str(facts["original_amount"]), delivery_sha256=binding["sha256"])
            affected.add(claim["claim_id"])
        if claim["claim_id"] in affected:
            amounts = [line["allowed_cents"] for line in claim["lines"]]
            claim["allowed_cents"] = sum(amounts) if None not in amounts else None
            stale = [d for d in claim["decision_ids"] if decisions[d]["Outcome"] == "approve"]
            if stale:
                claim["superseded_decision_ids"] = list(dict.fromkeys(claim.get("superseded_decision_ids", []) + stale))
                claim["decision_ids"] = [d for d in claim["decision_ids"] if d not in stale]
            claim.update(authorized_cents=None, balance_cents=None)
    return affected
