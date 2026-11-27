"""Render the current snapshot claims as the required nine-column CSV."""

import csv
import io
from pathlib import Path


FIELDS = (
    "claim_id", "revision", "trip_id", "status", "allowed_cents",
    "paid_cents", "balance_cents", "next_owner", "reason",
)


def render_claims(snapshot: dict) -> str:
    """Return deterministic CSV text, preserving claim order and known zeroes."""
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    for claim in snapshot["claims"]:
        writer.writerow({
            field: "" if claim[field] is None else claim[field]
            for field in FIELDS
        })
    return output.getvalue()


def write_claims(path: str | Path, snapshot: dict) -> Path:
    """Write the rendered CSV without replacing an existing output."""
    output_path = Path(path)
    with output_path.open("x", encoding="utf-8", newline="") as output:
        output.write(render_claims(snapshot))
    return output_path
