"""Select first deliveries and expose conflicting immutable payloads by arrival batch."""

from event_rules import within_case_clock


def deliveries(rows, id_field, batch):
    first = {}
    for row in sorted(rows, key=lambda item: item["Arrival batch"]):
        arrival = row["Arrival batch"]
        if arrival > batch:
            break
        event_id = row[id_field]
        original = first.get(event_id)
        if original is None:
            first[event_id] = row
        if arrival != batch:
            continue
        if original is None:
            yield row, None
        elif any(row[key] != original[key] for key in original if key != "Arrival batch"):
            yield row, original


def native_arrivals(sheets, updates):
    arrivals = {row["Arrival batch"] for tab in ("Finance activity", "Travel cancellations", "Review ledger")
                for row in sheets[tab]}
    return arrivals | {update["arrival_batch"] for update in updates}


def cancellation_deliveries(rows, batch, admitted, issues):
    """Retry the original pending confirmation when its referenced initiation is visible."""
    current = list(deliveries(rows, "Cancellation activity reference", batch))
    arriving = {r["Cancellation activity reference"] for r, conflict in current
                if r["Action"] == "requested" and not conflict}
    original = {}
    for row in sorted(rows, key=lambda r: r["Arrival batch"]):
        if row["Arrival batch"] < batch:
            original.setdefault(row["Cancellation activity reference"], row)
    for event, row in original.items():
        if (row["Action"] == "confirmed" and row["Initiation activity reference"] in arriving
                and event not in admitted and event in issues):
            current.append((row, None))
    return sorted(current, key=lambda pair: pair[0]["Action"] != "requested")


def visible_registers(sheets, batch, source):
    """Expose arrived records. Keep unusable activity timestamps as findings, outside the event stream."""
    visible = dict(sheets)
    clock_issues = {}
    for tab, key, owner in (("Finance activity", "Activity reference", "Finance"),
                            ("Travel cancellations", "Cancellation activity reference", "Travel Administration")):
        rows = []
        first = {}
        for row in sorted(sheets[tab], key=lambda item: item["Arrival batch"]):
            if row["Arrival batch"] > batch:
                break
            original = first.setdefault(row[key], row)
            timely = within_case_clock(row["Activity time (UTC)"], source)
            original_timely = within_case_clock(original["Activity time (UTC)"], source)
            if timely and original_timely:
                rows.append(row)
                continue
            if row["Arrival batch"] != batch:
                continue
            links = (dict(claim_id=original["Claim reference"], request_id=original["Request reference"])
                     if tab == "Finance activity" else dict(cancellation_id=original["Cancellation reference"]))
            conflict = any(row[k] != original[k] for k in original if k != "Arrival batch")
            reason = ("Conflicting activity replay with a missing or out-of-clock timestamp" if conflict
                      else "Activity time is missing or outside the Amsterdam case clock")
            clock_issues[row[key]] = dict(record_id=row[key], owner=owner, reason=reason,
                resolution_needed="Verify the original activity and timestamp", **links)
        visible[tab] = rows
    # Invalid review times remain visible to the decision validator as rejected evidence.
    ledger = [row for row in sheets["Review ledger"] if row["Arrival batch"] <= batch]
    arrived = {row["Decision reference"] for row in ledger}
    visible["Review ledger"] = ledger
    visible["Review packets"] = [row for row in sheets["Review packets"] if row["Decision reference"] in arrived]
    return visible, clock_issues
