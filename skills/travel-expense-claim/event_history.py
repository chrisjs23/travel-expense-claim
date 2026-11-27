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
