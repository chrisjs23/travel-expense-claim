"""Extract the structured receipt fields from the retained Receipt Binder PDF."""

from pathlib import Path
import re
from typing import Any

from pypdf import PdfReader


_FIELD_NAMES = {
    "Receipt reference": "receipt_id",
    "Employee": "employee",
    "Trip reference": "trip",
    "Category": "category",
    "Currency": "currency",
    "Gross amount": "gross_amount",
    "Documented units": "documented_units",
    "Issued date": "issued_date",
}
_RECEIPT = re.compile(r"^Receipt reference:\s*(.*?)\s*$")
_EXPENSE = re.compile(r"^Expense reference:\s*(.*?)\s*$")


def load_receipts(path: str | Path) -> dict[str, dict[str, Any]]:
    """Return one receipt record per Expense reference, preserving source text.

    Missing source fields are represented as ``None``. ``source_page`` is the
    one-based PDF page number; all other field values remain strings.
    """
    receipts: dict[str, dict[str, Any]] = {}
    reader = PdfReader(str(path))
    for page_number, page in enumerate(reader.pages, start=1):
        current: dict[str, Any] | None = None
        for line in (page.extract_text() or "").splitlines():
            line = line.strip()
            match = _RECEIPT.match(line)
            if match:
                if current is not None and current.get("expense_reference"):
                    _store(receipts, current)
                current = {
                    "expense_reference": None,
                    "receipt_id": match.group(1),
                    "employee": None,
                    "trip": None,
                    "category": None,
                    "currency": None,
                    "gross_amount": None,
                    "documented_units": None,
                    "issued_date": None,
                    "source_page": page_number,
                }
                continue
            match = _EXPENSE.match(line)
            if match:
                if current is None:
                    current = _empty_record(page_number)
                current["expense_reference"] = match.group(1)
                continue
            if current is None or ":" not in line:
                continue
            label, value = (part.strip() for part in line.split(":", 1))
            field = _FIELD_NAMES.get(label)
            if field:
                current[field] = value
        if current is not None and current.get("expense_reference"):
            _store(receipts, current)
    return receipts


def _empty_record(page_number: int) -> dict[str, Any]:
    return {
        "expense_reference": None,
        "receipt_id": None,
        "employee": None,
        "trip": None,
        "category": None,
        "currency": None,
        "gross_amount": None,
        "documented_units": None,
        "issued_date": None,
        "source_page": page_number,
    }


def _store(receipts: dict[str, dict[str, Any]], record: dict[str, Any]) -> None:
    reference = record["expense_reference"]
    if reference in receipts:
        raise ValueError(f"duplicate Expense reference: {reference}")
    receipts[reference] = record
