"""Read structured claim revisions from a retained claim-updates PDF."""

import re
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from pypdf import PdfReader


FIELD_LABELS = (
    "Claim reference", "Revision", "Arrival batch", "Employee",
    "Trip reference", "Trip revision", "Submitted date", "Status",
    "Related earlier claims",
)
LINE_RE = re.compile(
    r"^(\d+)\s+(COST-\S+)\s+(R-\S+)\s+(\d{4}-\d{2}-\d{2})\s+"
    r"([0-9]+(?:\.[0-9]+)?)\s+([A-Z]{3})$", re.MULTILINE
)


def _field(text, label):
    match = re.search(rf"^{re.escape(label)}:[^\S\r\n]*(.*)$", text, re.MULTILINE)
    if not match:
        raise ValueError(f"Missing {label}")
    return match.group(1).strip()


def _optional_field(text, label):
    match = re.search(rf"^{re.escape(label)}:[^\S\r\n]*(.*)$", text, re.MULTILINE)
    return match.group(1).strip() if match else None


def _exception(text):
    if re.search(r"^Finance exception:\s*Not supplied\s*$", text, re.MULTILINE):
        return None
    if not re.search(r"^Finance exception\s*$", text, re.MULTILINE):
        raise ValueError("Missing Finance exception section")
    # The final reason and list of covered issues can span multiple PDF lines.
    _, _, reason = text.partition("Exception reason:")
    reason = " ".join(reason.split())
    allowed = _optional_field(text, "Allowed original amount")
    try:
        amount = Decimal(allowed) if allowed else None
    except InvalidOperation:
        amount = None
    rev = _optional_field(text, "Applies to revision") or ""
    coverage = re.search(r"^Covered issues:[ \t]*(.*?)(?=^Travel cancellation reference:|^Exception reason:|\Z)",
                         text, re.MULTILINE | re.DOTALL)
    return {
        "authorizing_officer": _optional_field(text, "Authorizing Finance officer"),
        "claim_id": _optional_field(text, "Applies to claim"),
        "revision": int(rev) if rev.isdecimal() else None,
        "cost_id": _optional_field(text, "Expense reference"),
        "allowed_original_amount": amount,
        "covered_issues": coverage.group(1).strip() if coverage else None,
        "cancellation_id": _optional_field(text, "Travel cancellation reference"),
        "reason": reason,
    }


def read_updates(path: str | Path) -> list[dict]:
    """Return one parsed record per PDF page without interpreting its facts."""
    records = []
    for page_number, page in enumerate(PdfReader(path).pages, 1):
        text = page.extract_text() or ""
        values = {label: _field(text, label) for label in FIELD_LABELS}
        lines = [
            {
                "line_number": int(match.group(1)),
                "cost_id": match.group(2),
                "receipt_id": match.group(3),
                "first_submitted_date": date.fromisoformat(match.group(4)),
                "original_amount": Decimal(match.group(5)),
                "currency": match.group(6),
            }
            for match in LINE_RE.finditer(text)
        ]
        if not lines:
            raise ValueError(f"No expense lines on page {page_number}")
        related = values["Related earlier claims"]
        records.append({
            "page_number": page_number,
            "claim_id": values["Claim reference"],
            "revision": int(values["Revision"]),
            "arrival_batch": int(values["Arrival batch"]),
            "employee_id": values["Employee"],
            "trip_id": values["Trip reference"],
            "trip_revision": int(values["Trip revision"]),
            "submitted_date": date.fromisoformat(values["Submitted date"]),
            "status": values["Status"],
            "related_earlier_claims": [] if related == "None" else related.split(),
            "lines": lines,
            "finance_exception": _exception(text),
        })
    return records
