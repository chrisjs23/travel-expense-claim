from pathlib import Path
import sys
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "travel-expense-claim"))
from capture import workbook_business_version


def _workbook(path: Path, values: list[str], declared_tabs: int | None = None) -> None:
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("xl/sharedStrings.xml", f'<sst xmlns="{ns}">' + "".join(
            f"<si><t>{value}</t></si>" for value in values) + "</sst>")
        for index, value in enumerate(values, 1):
            archive.writestr(f"xl/worksheets/sheet{index}.xml",
                             f'<worksheet xmlns="{ns}"><sheetData><row r="2">'
                             f'<c r="A2" t="s"><v>{index - 1}</v></c>'
                             '</row></sheetData></worksheet>')
        rel = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
        archive.writestr("xl/_rels/workbook.xml.rels", "<Relationships>" + "".join(
            f'<Relationship Id="rId{i}" Target="worksheets/sheet{i}.xml" Type="{rel}/worksheet"/>'
            for i in range(1, len(values) + 1)) + "</Relationships>")
        archive.writestr("xl/workbook.xml",
                         f'<workbook xmlns="{ns}"><sheets>' + "".join(
                             f'<sheet name="Tab{index}" sheetId="{index}" '
                             f'r:id="rId{index}" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"/>'
                             for index in range(1, (declared_tabs or len(values)) + 1)) + '</sheets></workbook>')


def test_workbook_business_version_requires_same_explicit_label_on_every_tab(tmp_path: Path) -> None:
    path = tmp_path / "registers.xlsx"
    _workbook(path, ["Synthetic business records. SRC-D-3.",
                     "Synthetic business records. SRC-D-3."])
    assert workbook_business_version(path) == "SRC-D-3"

    _workbook(path, ["Synthetic business records. SRC-D-3.",
                     "Synthetic business records. SRC-D-4."])
    assert workbook_business_version(path) is None

    _workbook(path, ["Synthetic business records. SRC-D-3.", "mentions SRC-D-3 only"])
    assert workbook_business_version(path) is None

    _workbook(path, ["Synthetic business records. SRC-D-3.",
                     "Synthetic business records. SRC-D-3."], declared_tabs=3)
    assert workbook_business_version(path) is None
