from pathlib import Path
import sys
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "travel-expense-claim"))
import receipts


ROOT = Path(__file__).resolve().parents[1]
RETAINED_PDF = ROOT / "artifacts/runs/run-20261127-stage1/retained/receipts.pdf"


def test_retained_receipt_binder_has_203_unique_expense_references() -> None:
    receipts_by_expense = receipts.load_receipts(RETAINED_PDF)
    assert len(receipts_by_expense) == 203
    assert len(set(receipts_by_expense)) == 203
    assert receipts_by_expense["COST-01"] == {
        "expense_reference": "COST-01",
        "receipt_id": "R-COST-01",
        "employee": "EMP-01",
        "trip": "T01",
        "category": "transport",
        "currency": "EUR",
        "gross_amount": "100.00",
        "documented_units": "1",
        "issued_date": "2026-09-01",
        "source_page": 1,
    }


def test_missing_fields_are_none_and_numeric_text_is_preserved(monkeypatch) -> None:
    text = "\n".join(
        [
            "Receipt reference: R-X",
            "Expense reference: COST-X",
            "Gross amount: 001.2300",
        ]
    )
    monkeypatch.setattr(receipts, "PdfReader", lambda _: SimpleNamespace(pages=[SimpleNamespace(extract_text=lambda: text)]))

    parsed = receipts.load_receipts("synthetic.pdf")["COST-X"]
    assert parsed["receipt_id"] == "R-X"
    assert parsed["gross_amount"] == "001.2300"
    assert parsed["currency"] is None
    assert parsed["documented_units"] is None
    assert parsed["source_page"] == 1
