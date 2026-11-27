"""Read the retained travel registers workbook without interpreting its contents."""

from pathlib import Path
from typing import Any

from openpyxl import load_workbook


def load_registers(path: str | Path) -> dict[str, list[dict[str, Any]]]:
    """Return populated workbook rows, keyed by their exact row-5 headers.

    The workbook is opened read-only with cached formula results so numeric
    cells retain the precision exposed by Excel/openpyxl. Arrival batch values
    are preserved as ordinary fields for callers to filter explicitly.
    """
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        result: dict[str, list[dict[str, Any]]] = {}
        for sheet in workbook.worksheets:
            header_values = next(
                sheet.iter_rows(min_row=5, max_row=5, values_only=True), ()
            )
            headers = list(header_values)
            while headers and headers[-1] is None:
                headers.pop()

            rows: list[dict[str, Any]] = []
            for values in sheet.iter_rows(min_row=6, max_col=len(headers), values_only=True):
                row = dict(zip(headers, values))
                if any(value is not None and value != "" for value in row.values()):
                    rows.append(row)
            result[sheet.title] = rows
        return result
    finally:
        workbook.close()
