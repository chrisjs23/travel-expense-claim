"""Shared money and filing-date rules for initial claims and revisions."""

import calendar
from datetime import date
from decimal import Decimal, ROUND_HALF_UP


def deadline(trip_end):
    month = trip_end.month + 2
    year = trip_end.year + (month - 1) // 12
    month = (month - 1) % 12 + 1
    return date(year, month, min(trip_end.day, calendar.monthrange(year, month)[1]))


def conversion_rate(currency, paid_date, rates):
    if currency == "EUR":
        return Decimal("1")
    matching = [row for row in rates
                if row["Currency"] == currency and row["Rate date"].date() == paid_date.date()]
    return Decimal(str(matching[0]["EUR per currency unit"])) if len(matching) == 1 else None


def eur_cents(original_amount, currency, paid_date, rates):
    rate = conversion_rate(currency, paid_date, rates)
    if rate is None:
        return None
    return int((Decimal(original_amount) * rate * 100)
               .quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def timing_findings(first_submitted, paid_date, trip_end, covered_issues=""):
    findings = []
    covered = {item.strip().lower() for item in str(covered_issues or "").splitlines()}
    if paid_date is not None and paid_date.date() > first_submitted:
        findings.append("Cost was submitted before employee payment")
    if first_submitted > deadline(trip_end.date()) and "late filing" not in covered:
        findings.append("Late filing requires version-bound Finance exception")
    return findings


def review_line(line, trip, person, receipt, payment, sheets, source_ids, exception=None):
    cost = line["cost_id"]
    born = line["first_submitted_date"]
    currency = line["currency"]
    amount = line["original_amount"]
    result = dict(cost_id=cost, first_submitted_date=born.isoformat(), source_ids=source_ids,
                  status="unresolved", allowed_cents=None)
    scoped = exception if exception and exception["cost_id"] == cost else None
    paid = payment["Paid date"] if payment else None
    problems = timing_findings(born, paid, trip["End date"]) if trip else []
    result["filing_findings"] = problems.copy()
    if scoped and trip:
        problems = timing_findings(born, paid, trip["End date"], scoped["covered_issues"])
    if not (trip and person and receipt and payment):
        problems.append("Trip, directory, receipt or settled merchant proof missing")
    elif not (receipt["receipt_id"] == payment["Receipt reference"] == line["receipt_id"]
              and receipt["employee"] == payment["Employee ID"] == person["Employee ID"]
              and receipt["trip"] == payment["Trip reference"] == trip["Trip reference"]
              and receipt["currency"] == payment["Currency"] == currency
              and Decimal(receipt["gross_amount"]) == Decimal(str(payment["Gross amount"])) == amount
              and payment["Payment status"] == "settled" and paid):
        problems.append("Claim, receipt and settled merchant proof do not match")
    category = receipt["category"] if receipt else None
    if receipt and category not in ("personal", "transport", "conference", "lodging", "meals"):
        problems.append(f"Unknown category {category}; Finance disposition needed")
    if category in ("lodging", "meals") and trip and paid:
        caps = [row for row in sheets["Caps"] if row["Destination"] == trip["Destination"]
                and row["Category"] == category and row["Currency"] == currency
                and row["Effective from"].date() <= paid.date() <= row["Effective to"].date()]
        units = str(receipt["documented_units"])
        if len(caps) != 1 or not units.isdecimal() or int(units) < 1:
            problems.append("Applicable cap or positive documented units missing")
        else:
            amount = min(amount, Decimal(str(caps[0]["Amount per unit"])) * int(units))
    if scoped:
        amount = scoped["allowed_original_amount"]
    allowed = 0 if category == "personal" else (
        eur_cents(amount, currency, paid, sheets["FX"]) if paid else None)
    if paid and allowed is None:
        problems.append("Exact Finance FX rate for employee payment date missing")
    result["findings"] = problems
    if problems:
        result["reason"] = "; ".join(problems)
    elif category == "personal":
        result.update(status="excluded", allowed_cents=0, reason="Personal purchase")
    else:
        result.update(status="supported", allowed_cents=allowed,
                      reason="Matched paid proof and policy amount" + ("; Finance exception applied" if scoped else ""))
    return result
