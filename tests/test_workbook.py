from pathlib import Path
import sys

import pytest
from openpyxl import Workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "travel-expense-claim"))
from workbook import load_registers


def test_load_registers_uses_row_five_headers_and_skips_empty_rows(tmp_path: Path) -> None:
    path = tmp_path / "registers.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Review ledger"
    sheet.append(["title row"])
    sheet.append(["subtitle"])
    sheet.append(["notes"])
    sheet.append([None])
    sheet.append(["ID", "Arrival batch", "Amount"])
    sheet.append(["R-1", "stage1", 12.34])
    sheet.append([None, None, None])
    workbook.save(path)

    assert load_registers(path) == {
        "Review ledger": [
            {"ID": "R-1", "Arrival batch": "stage1", "Amount": 12.34}
        ]
    }


@pytest.mark.parametrize(
    ("sheet_name", "id_header"),
    [
        ("Review ledger", "Review ID"),
        ("Finance activity", "Finance event ID"),
        ("Travel cancellations", "Cancellation ID"),
    ],
)
def test_load_registers_preserves_batch_fields_without_cross_sheet_mixing(
    tmp_path: Path, sheet_name: str, id_header: str
) -> None:
    path = tmp_path / "registers.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = sheet_name
    for _ in range(4):
        sheet.append(["metadata"])
    sheet.append([id_header, "Arrival batch"])
    sheet.append(["ITEM-1", "stage1"])
    other = workbook.create_sheet("Other")
    for _ in range(4):
        other.append(["metadata"])
    other.append(["ID", "Arrival batch"])
    other.append(["OTHER-1", "stage2"])
    workbook.save(path)

    rows = load_registers(path)
    assert rows[sheet_name] == [{id_header: "ITEM-1", "Arrival batch": "stage1"}]
    assert rows["Other"] == [{"ID": "OTHER-1", "Arrival batch": "stage2"}]


def test_retained_registers_batch_counts() -> None:
    path = (Path(__file__).resolve().parents[1] /
            "artifacts/runs/run-20261127-stage1/retained/registers.xlsx")
    rows = load_registers(path)
    assert sum(row["Arrival batch"] == 1 for row in rows["Review ledger"]) == 289
    assert sum(row["Arrival batch"] == 1 for row in rows["Finance activity"]) == 100
    assert sum(row["Arrival batch"] == 1 for row in rows["Travel cancellations"]) == 2
    assert any(row["Activity reference"] == "F-C01-accepted"
               for row in rows["Finance activity"])
