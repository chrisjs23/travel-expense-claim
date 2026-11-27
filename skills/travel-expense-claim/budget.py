"""Calculate department/project/period budget availability from retained facts."""

from collections import defaultdict
from decimal import Decimal


def _cents(value):
    return int((Decimal(str(value)) * 100).quantize(Decimal("1")))


def budget_review(snapshot, sheets):
    """Return JSON-ready budget groups with net spend and remaining commitments.

    Existing ledger obligations and request-backed Finance activity are both
    included. A settled portion reduces the remaining commitment by the same
    amount, so it is counted once as net settled spend.
    """
    people = {row["Employee ID"]: row for row in sheets["People"]}
    trips = {row["Trip reference"]: row for row in sheets["Trips"]}
    packets = {row["Decision reference"]: row for row in sheets["Review packets"]}
    decisions_by_request = {
        request["request_id"]: [packets[decision_id] for decision_id in request["decision_ids"]
                                if decision_id in packets]
        for request in snapshot["requests"]
    }

    groups = {}
    for row in sheets["Budget"]:
        key = (row["Department"], row["Project"], str(row["Budget period"]))
        group = groups.setdefault(key, {
            "department": key[0], "project": key[1], "period": key[2],
            "ledger_references": [], "allocation_cents": 0,
            "net_settled_cents": 0, "remaining_commitments_cents": 0,
            "available_cents": 0, "request_ids": [],
        })
        group["ledger_references"].append(row["Ledger reference"])
        amount = _cents(row["Allocation or commitment (EUR)"] or 0)
        if row["Entry type"] == "allocation":
            group["allocation_cents"] += amount
        elif row["Entry type"] == "obligation":
            settled = _cents(row["Settled (EUR)"] or 0)
            refunded = _cents(row["Refunded (EUR)"] or 0)
            group["net_settled_cents"] += settled - refunded
            group["remaining_commitments_cents"] += max(amount - settled, 0)

    activity = {}
    for row in sheets["Finance activity"]:
        event_id = row["Activity reference"]
        if event_id not in activity or row["Arrival batch"] < activity[event_id]["Arrival batch"]:
            activity[event_id] = row
    admitted = set(snapshot.get("admitted_event_ids", []))
    paid_by_request = defaultdict(int)
    for event_id in admitted:
        row = activity.get(event_id)
        if row is None:
            continue
        request_id = row["Request reference"]
        if row["Activity type"] == "settled":
            paid_by_request[request_id] += _cents(row["Amount (EUR)"])
        elif row["Activity type"] == "refund":
            paid_by_request[request_id] -= _cents(row["Amount (EUR)"])

    for request in snapshot["requests"]:
        request_packets = decisions_by_request[request["request_id"]]
        claim = next((row for row in snapshot.get("claims", [])
                      if row["claim_id"] == request["claim_id"]), None)
        packet = request_packets[0] if request_packets else None
        trip_id = packet["Trip reference"] if packet else (claim["trip_id"] if claim else None)
        trip = trips.get(trip_id)
        employee_id = packet["Employee ID"] if packet else (trip["Employee ID"] if trip else None)
        person = people.get(employee_id)
        if not trip or not person:
            continue
        key = (person["Department"], person["Project"], str(person["Budget period"]))
        group = groups.get(key)
        if group is None:
            continue

        if request["status"] != "cancelled":
            group["request_ids"].append(request["request_id"])
            paid = paid_by_request[request["request_id"]]
            group["net_settled_cents"] += paid
            group["remaining_commitments_cents"] += max(request["amount_cents"] - paid, 0)
        else:
            group["net_settled_cents"] += paid_by_request[request["request_id"]]

    for group in groups.values():
        group["available_cents"] = (group["allocation_cents"]
                                    - group["net_settled_cents"]
                                    - group["remaining_commitments_cents"])
        group["ledger_references"].sort()
        group["request_ids"].sort()

    return sorted(groups.values(), key=lambda group: (
        group["department"], group["project"], group["period"]))
