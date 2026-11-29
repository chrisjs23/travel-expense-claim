"""Shared evidence, money and filing rules for initial claims and revisions."""

import calendar
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from zoneinfo import ZoneInfo


PERMIT_REASONS = {
    "late_permit": "Permit approval occurred after the first commitment",
    "permit_unapproved": "Permit approval missing or invalid",
}
LATE_FILING = "Late filing requires version-bound Finance exception"
FX_MISSING = "Exact Finance FX rate for employee payment date missing"


def deadline(trip_end):
    month = trip_end.month + 2
    year = trip_end.year + (month - 1) // 12
    month = (month - 1) % 12 + 1
    return date(year, month, min(trip_end.day, calendar.monthrange(year, month)[1]))


def decimal_value(value):
    try:
        number = Decimal(str(value))
        return number if number.is_finite() else None
    except InvalidOperation:
        return None


def _receipt_matches(identity, receipt):
    return bool(receipt and identity == (
        receipt["employee"], receipt["trip"], receipt["expense_reference"], receipt["receipt_id"],
        receipt["currency"], decimal_value(receipt["gross_amount"])))


def _settled_matches(identity, rows):
    matches = []
    for row in rows:
        if (row["Expense reference"] == identity[2] and row["Payment status"] == "settled"
                and row["Transaction reference"] and isinstance(row["Paid date"], datetime)
                and identity == (row["Employee ID"], row["Trip reference"], row["Expense reference"],
                                 row["Receipt reference"], row["Currency"], decimal_value(row["Gross amount"]))
                and row not in matches):
            matches.append(row)
    return matches


def matching_payments(line, trip, person, receipt, rows):
    """Match the complete claim/receipt identity before counting distinct transactions."""
    if not (trip and person and trip["Employee ID"] == person["Employee ID"]):
        return []
    identity = (person["Employee ID"], trip["Trip reference"], line["cost_id"],
                line["receipt_id"], line["currency"], line["original_amount"])
    return _settled_matches(identity, rows) if _receipt_matches(identity, receipt) else []


def line_proof(claim, line, sheets, receipts):
    """Look up receipt and merchant evidence independently for this exact claim line."""
    trip = next((t for t in sheets["Trips"] if (t["Trip reference"], t["Trip revision"])
                 == (claim["trip_id"], claim["trip_revision"])), None)
    receipt = receipts.get(line["cost_id"])
    employee = claim.get("claimant_id", trip["Employee ID"] if trip else None)
    identity = (employee, claim["trip_id"], line["cost_id"],
                line.get("receipt_id"), line.get("currency"), decimal_value(line.get("claimed_amount")))
    valid = bool(trip and trip["Employee ID"] == employee and all(part is not None for part in identity)
                 and any(person["Employee ID"] == employee for person in sheets["People"]))
    has_receipt = valid and _receipt_matches(identity, receipt)
    rows = _settled_matches(identity, sheets["Merchant payments"]) if valid else []
    return dict(receipt=has_receipt, receipt_id=receipt["receipt_id"] if has_receipt else None,
                receipt_page=receipt["source_page"] if has_receipt else None, merchant=len(rows) == 1,
                merchant_transaction_ids=[row["Transaction reference"] for row in rows],
                paid_date=rows[0]["Paid date"].date().isoformat() if len(rows) == 1 else None)


def _rates(currency, paid_date, rates):
    return [row for row in rates if row["Currency"] == currency
            and isinstance(row["Rate date"], datetime) and row["Rate date"].date() == paid_date.date()]


def conversion_rate(currency, paid_date, rates):
    if currency == "EUR":
        return Decimal("1")
    matching = _rates(currency, paid_date, rates)
    rate = decimal_value(matching[0]["EUR per currency unit"]) if len(matching) == 1 else None
    return rate if rate and rate > 0 else None


def _cents(amount, rate):
    if amount is None or rate is None:
        return None
    return int((amount * rate * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def covered_issues(exception):
    return {item.strip().lower().replace(" ", "_") for item in
            str(exception.get("covered_issues") or "").splitlines() if item.strip().lower() not in ("", "none")}


def exception_problem(exception, claim, person, line, applicable, cancellation_ids):
    amount = decimal_value(exception.get("allowed_original_amount"))
    if (not person or exception["authorizing_officer"] != person["Finance officer"]
            or (exception["claim_id"], exception["revision"]) != (claim["claim_id"], claim["revision"])
            or exception["cost_id"] != line["cost_id"] or not str(exception.get("reason") or "").strip()
            or exception.get("covered_issues") is None or amount is None or amount < 0):
        return "Finance exception lacks the required officer, claim revision, cost, amount or reason"
    covered = covered_issues(exception)
    if not covered <= applicable:
        return "Finance exception names an issue that is not established for this cost"
    if ("travel_cancellation" in covered and exception.get("cancellation_id") not in cancellation_ids
            or "travel_cancellation" not in covered and exception.get("cancellation_id")):
        return "Finance exception does not identify the applicable confirmed cancellation"
    return None


def exception_record(exception, page):
    return dict(officer=exception["authorizing_officer"], cost_id=exception["cost_id"],
                allowed_original_cents=int(exception["allowed_original_amount"] * 100),
                covered_issues=exception["covered_issues"], cancellation_id=exception["cancellation_id"],
                source_page=page, reason=exception["reason"])


def category_amount(amount, currency, category, receipt, trip, paid, caps, problems):
    if receipt and category not in ("personal", "transport", "conference", "lodging", "meals"):
        problems.append(f"Unknown category {category}; Finance disposition needed")
        return None, None
    if not paid:
        return None, None
    if category == "personal":
        return Decimal("0"), None
    if category in ("transport", "conference"):
        return amount, None
    matches = [row for row in caps if row["Destination"] == trip["Destination"]
               and row["Category"] == category and row["Currency"] == currency
               and row["Effective from"].date() <= paid.date() <= row["Effective to"].date()]
    units = str(receipt["documented_units"])
    cap = decimal_value(matches[0]["Amount per unit"]) if len(matches) == 1 else None
    if cap is None or cap < 0 or not units.isdecimal() or int(units) < 1:
        problems.append("Applicable cap or positive documented units missing")
        return None, None
    return min(amount, cap * int(units)), matches[0]["Cap reference"]


def cancellations_after_payment(claim, paid, cancellations, timezone_name):
    if not paid:
        return set()
    zone = ZoneInfo(timezone_name)
    covered = set()
    for cancellation in cancellations:
        if ((cancellation["trip_id"], cancellation["trip_revision"]) == (claim["trip_id"], claim["trip_revision"])
                and cancellation["status"] == "confirmed"):
            confirmed = datetime.fromisoformat(cancellation["confirmed_at"].replace("Z", "+00:00"))
            if paid.date() < confirmed.astimezone(zone).date():
                covered.add(cancellation["cancellation_id"])
    return covered


def review_line(line, trip, person, receipt, sheets, source_ids, exception=None, *,
                claim=None, permit=None, cancellations=(), timezone_name="Europe/Amsterdam"):
    """A claim context enables cost-scoped eligibility in newly sealed runs."""
    cost = line["cost_id"]
    born = line["first_submitted_date"]
    amount = line["original_amount"]
    currency = line["currency"]
    matches = matching_payments(line, trip, person, receipt, sheets["Merchant payments"])
    payment = matches[0] if len(matches) == 1 else None
    paid = payment["Paid date"] if payment else None
    dates = {m["Paid date"].date() for m in matches}
    # Multiple candidate transactions can establish the same rate/cap date while the proof stays on hold.
    calculation_date = matches[0]["Paid date"] if len(dates) == 1 else None
    result = dict(cost_id=cost, first_submitted_date=born.isoformat(), source_ids=source_ids,
                  status="unresolved", allowed_cents=None)
    problems = []
    if paid and paid.date() > born:
        problems.append("Cost was submitted before employee payment")
    if trip and born > deadline(trip["End date"].date()):
        problems.append(LATE_FILING)
    result["filing_findings"] = problems.copy()
    applicable = {"late_filing"} if LATE_FILING in problems else set()
    if len(matches) > 1:
        problems.append("Multiple matching settled merchant transactions")
    elif not payment:
        problems.append("Trip, directory, receipt or settled merchant proof missing")
    category = receipt["category"] if receipt else None
    policy_amount, cap_ref = category_amount(amount, currency, category, receipt, trip, calculation_date, sheets["Caps"], problems)
    rate = conversion_rate(currency, calculation_date, sheets["FX"]) if calculation_date else None
    if paid and rate is None and category != "personal":
        problems.append(FX_MISSING)
    policy_cents = 0 if policy_amount == 0 else _cents(policy_amount, rate)
    allowed = policy_cents
    scoped = exception if exception and exception["cost_id"] == cost else None
    permit_finding = (permit or {}).get("finding")
    if claim is not None:
        fx_rows = _rates(currency, calculation_date, sheets["FX"]) if calculation_date else []
        fx_ref = (fx_rows[0]["Rate reference"] if len(fx_rows) == 1 and rate is not None and
                  decimal_value(fx_rows[0]["EUR per currency unit"]) == rate else None)
        result.update(claim_page=claim["page_number"], receipt_id=line["receipt_id"],
                      receipt_page=receipt["source_page"] if receipt else None, currency=currency, claimed_amount=str(amount),
                      documented_amount=receipt["gross_amount"] if receipt and receipt["currency"] == currency else None,
                      merchant_transaction_ids=sorted({m["Transaction reference"] for m in matches}),
                      paid_date=paid.date().isoformat() if paid else None, category=category,
                      fx_reference=fx_ref,
                      eur_per_unit=str(rate) if rate is not None else None, cap_reference=cap_ref,
                      policy_amount_cents=policy_cents, filing_deadline=deadline(trip["End date"].date()).isoformat()
                      if trip else None)
        if permit_finding and category != "personal":
            applicable.add(permit_finding)
            result.update(permit_finding=permit_finding, permit_id=permit["permit_id"])
            problems.append(PERMIT_REASONS[permit_finding])
        if scoped:
            cancellation_ids = cancellations_after_payment(claim, paid, cancellations, timezone_name)
            if cancellation_ids:
                applicable.add("travel_cancellation")
            problem = exception_problem(scoped, claim, person, line, applicable, cancellation_ids)
            if problem:
                problems.append(problem)
                result["exception_problem"] = problem
                scoped = None
            else:
                result["exception_evidence"] = dict(source_id=source_ids[0], page=claim["page_number"],
                    claim_id=claim["claim_id"], revision=claim["revision"], cost_id=cost,
                    actor=scoped["authorizing_officer"], reason=scoped["reason"],
                    allowed_original_amount=str(scoped["allowed_original_amount"]),
                    resolved_findings=sorted(covered_issues(scoped)), cancellation_id=scoped["cancellation_id"])
    if scoped:
        covered = covered_issues(scoped)
        if "late_filing" in covered and LATE_FILING in problems:
            problems.remove(LATE_FILING)
        if permit_finding in covered and PERMIT_REASONS[permit_finding] in problems:
            problems.remove(PERMIT_REASONS[permit_finding])
        allowed = _cents(scoped["allowed_original_amount"], rate)
    result["findings"] = problems
    if problems:
        result["reason"] = "; ".join(problems)
        if claim is not None:
            employee_evidence = not payment or "Cost was submitted before employee payment" in problems
            role = "Employee ID" if employee_evidence and not result.get("exception_problem") else "Finance officer"
            result["owner"] = (person or {}).get(role) or "Travel Administration"
    elif category == "personal":
        result.update(status="excluded", allowed_cents=0, reason="Personal purchase")
    else:
        result.update(status="supported", allowed_cents=allowed,
                      reason="Matched paid proof and policy amount" + ("; Finance exception applied" if scoped else ""))
    return result
