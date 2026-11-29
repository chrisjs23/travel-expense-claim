"""Shared checks for the case clock and the current source manifest format."""

from datetime import date, datetime, time, timezone
from zoneinfo import ZoneInfo


from snapshot_chain import business_layout as current_source_format


def within_case_clock(value, source):
    if not isinstance(value, datetime):
        return False
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    clock = source["case_clock"]
    cutoff = datetime.combine(date.fromisoformat(clock["date"]), time.max,
                              tzinfo=ZoneInfo(clock["timezone"]))
    return value.astimezone(ZoneInfo(clock["timezone"])) <= cutoff


def finance_order(pair):
    row, _ = pair
    when = row["Activity time (UTC)"]
    stamp = (when.isoformat() if isinstance(when, datetime) else "")
    return stamp, row["Activity type"] != "accepted"


def finance_delivery_order(pair):
    row, first = pair
    order = finance_order(pair)
    # A backdated redelivery cannot act on a same-batch ID before its first payload.
    if first and first["Arrival batch"] == row["Arrival batch"]:
        order = max(order, finance_order((first, None)))
    return order, bool(first)


def late_transfers(events, request_id):
    rows = [r for r in events if r["Request reference"] == request_id]
    cancellations = [r["Activity time (UTC)"] for r in rows if r["Activity type"] == "cancelled"]
    return {r["Activity reference"] for r in rows if r["Activity type"] == "settled"
            and any(t < r["Activity time (UTC)"] for t in cancellations)}
