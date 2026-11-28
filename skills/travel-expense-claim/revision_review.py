"""Check a corrected claim against the native trip, review and cancellation records."""

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo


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


def cancellation_costs_covered(claim, cancellation_id):
    lines = [line for line in claim["lines"] if line["status"] != "excluded"]
    exception = claim.get("finance_exception") or {}
    return bool(lines) and all(disposition_covers_cost(exception, line["cost_id"], cancellation_id)
                               for line in lines)


def record_cancellation_findings(snapshot, sheets, timezone_name):
    """Retain the original finding on costs with settled employee payment evidence."""
    employees = {t["Trip reference"]: t["Employee ID"] for t in sheets["Trips"]}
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
            for line in claim["lines"]:
                payment = payments.get((employees[claim["trip_id"]], claim["trip_id"], line["cost_id"]))
                if not payment or payment["Paid date"].date() >= local_day:
                    continue
                cancellation_id = cancellation["cancellation_id"]
                findings = line.setdefault("cancellation_findings", {})
                findings[cancellation_id] = dict(
                    finding="travel_cancellation", trip_revision=cancellation["trip_revision"],
                    confirmation_event_id=cancellation["admitted_cancellation_event_ids"][-1],
                    merchant_payment_id=payment["Transaction reference"],
                    disposition_page=exception["source_page"] if
                    disposition_covers_cost(exception, line["cost_id"], cancellation_id) else None)
