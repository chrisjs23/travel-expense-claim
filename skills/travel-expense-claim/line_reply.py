"""Evidence checks for a narrowly scoped open foreign-exchange queue item."""

from datetime import datetime
from eligibility import decimal_value, matching_payments


_FX_REASON = "Exact Finance FX rate for employee payment date missing"


def _unique(rows, predicate):
    matches = [row for row in rows if predicate(row)]
    return matches[0] if len(matches) == 1 else None


def fx_reply(snapshot, item, sheets, receipts):
    """Return evidence for an exact open FX line action, or ``None``.

    This only verifies queue evidence; it does not approve a claim or change a
    ledger. The receipt's expense reference is the cost identity.
    """
    if not isinstance(snapshot, dict) or not isinstance(item, dict):
        return None
    cost = item.get("cost_id")
    if not (item.get("subject_type") == "claim"
            and item.get("status") == "open"
            and item.get("reason") == _FX_REASON
            and item.get("missing_fact") == _FX_REASON
            and item.get("expected_source_ids") == ["registers"]
            and item.get("item_id") == f"claim:{item.get('subject_id')}:r{item.get('revision')}:line:{cost}:fx"
            and item.get("run_id") == snapshot.get("run_id")):
        return None
    claim = _unique(snapshot.get("claims", []), lambda row:
                    row.get("claim_id") == item.get("subject_id"))
    if not claim or claim.get("revision") != item.get("revision"):
        return None
    line = _unique(claim.get("lines", []), lambda row: row.get("cost_id") == cost)
    current_rate = (line or {}).get("fx_reference") if snapshot.get("operational_handoff") == "case-actions-v1" else None
    if not line or (line.get("status") != "unresolved" and not line.get("fx_evidence") and not current_rate):
        return None
    receipt = receipts.get(cost)
    if not receipt or receipt.get("expense_reference") != cost:
        return None
    currency = receipt.get("currency")
    amount = decimal_value(receipt.get("gross_amount"))
    if not currency or amount is None or amount <= 0:
        return None
    trip = _unique(sheets.get("Trips", []), lambda row:
                   row.get("Trip reference") == claim.get("trip_id"))
    if not trip or trip["Trip revision"] != claim["trip_revision"]:
        return None
    person = _unique(sheets.get("People", []), lambda row:
                     row.get("Employee ID") == receipt.get("employee"))
    facts = dict(cost_id=cost, receipt_id=line.get("receipt_id", receipt.get("receipt_id")),
                 currency=line.get("currency", currency), original_amount=decimal_value(line.get("claimed_amount", amount)))
    payments = matching_payments(facts, trip, person, receipt, sheets.get("Merchant payments", []))
    if len(payments) != 1:
        return None
    paid = payments[0]["Paid date"]
    rates = sheets.get("FX", [])
    exact = [row for row in rates if row.get("Currency") == currency
             and isinstance(row.get("Rate date"), datetime)
             and row["Rate date"].date() == paid.date()]
    if len(exact) != 1:
        return None
    rate = decimal_value(exact[0].get("EUR per currency unit"))
    reference = exact[0].get("Rate reference")
    if rate is None or rate <= 0 or not isinstance(reference, str) or not reference.strip():
        return None
    if (current_rate and current_rate != reference) or sum(row.get("Rate reference") == reference for row in rates) != 1:
        return None
    evidence = line.get("fx_evidence")
    reply = dict(item_id=item["item_id"], subject_id=claim["claim_id"], revision=claim["revision"],
                 source_id="registers", event_id=reference, cost_id=cost, verified=True)
    if evidence is not None or snapshot.get("fx_delivery"):
        delivery = snapshot.get("fx_delivery") or {}
        if (not isinstance(evidence, dict) or evidence.get("reference") != reference
                or evidence.get("currency") != currency
                or evidence.get("rate_date") != paid.date().isoformat()
                or decimal_value(evidence.get("eur_per_unit")) != rate
                or decimal_value(evidence.get("original_amount")) != amount
                or evidence.get("delivery_sha256") != delivery.get("sha256")
                or not delivery.get("path") or not delivery.get("sha256")):
            return None
        reply["delivery_sha256"] = evidence["delivery_sha256"]
    return reply
