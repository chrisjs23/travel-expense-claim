"""Select first deliveries and expose conflicting immutable payloads by arrival batch."""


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
