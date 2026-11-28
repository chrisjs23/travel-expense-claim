"""Independent business totals, source coverage and seal boundaries for the final delivery."""
import csv
import hashlib
import json
import shutil
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import load_workbook
from pypdf import PdfReader, PdfWriter

from batch2 import batch_two
from source_inventory import inventory
from verify_capture import require_compatible, verify

ROOT = Path(__file__).resolve().parents[1]
FINAL = ROOT / "artifacts/runs/run-20261128-final-primary"


def read(path):
    return json.loads(path.read_bytes())


def test_primary_matches_native_arrivals_cash_and_scoped_decisions():
    manifest = read(FINAL / "sources.json")
    book = load_workbook(FINAL / "retained/registers.xlsx", read_only=True, data_only=True)
    def rows(sheet):
        values = book[sheet].iter_rows(min_row=5, values_only=True)
        headers = next(values)
        return [dict(zip(headers, row)) for row in values if any(row)]
    ledger = rows("Review ledger")
    finance = rows("Finance activity")
    cancels = rows("Travel cancellations")
    book.close()
    arrivals = {x["Arrival batch"] for x in ledger + finance + cancels}
    assert arrivals == {1, 2, 3, 4}
    paths = sorted((FINAL / "batches").iterdir())
    assert [p.name for p in paths] == [f"batch-{int(n)}.json" for n in sorted(arrivals)]
    assert "test-fixture" not in (FINAL / "report.md").read_text()
    sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
    registers = next(x for x in manifest["files"] if x["source_id"] == "registers")
    assert registers["version"] == "SRC-D-3" and registers["http_last_modified"] is None
    for batch, path in enumerate(paths, 1):
        snapshot = read(path)
        assert snapshot["predecessor"] == (None if batch == 1 else
            {"path": paths[batch - 2].name, "sha256": sha(paths[batch - 2])})
        assert snapshot["source_binding"] == {"path": "../sources.json", "sha256": sha(FINAL / "sources.json")}
        paid = defaultdict(int)
        transfers = {}
        seen = set()
        for row in sorted(finance, key=lambda r: (r["Arrival batch"], r["Activity time (UTC)"])):
            event = row["Activity reference"]
            if row["Arrival batch"] > batch or event in seen:
                continue
            seen.add(event)
            kind, req = row["Activity type"], row["Request reference"]
            if kind in ("refund", "settled"):
                amount = int(Decimal(str(row["Amount (EUR)"])) * 100)
                if kind == "refund":
                    assert transfers[row["Original activity reference"]] == req
                    amount = -amount
                else:
                    transfers[event] = req
                paid[row["Claim reference"]] += amount
        assert sum(paid.values()) == (0, 1153915, 1163415, 1203415)[batch - 1]
        assert all(c["paid_cents"] == paid[c["claim_id"]] for c in snapshot["claims"])
    claims = {c["claim_id"]: c for c in snapshot["claims"]}
    with (FINAL / "claims.csv").open() as csv_file:
        csv_rows = {r["claim_id"]: r for r in csv.DictReader(csv_file)}
    assert len(claims) == len(csv_rows) == 121
    for cid, row in csv_rows.items():
        c = claims[cid]
        for key in ("revision", "trip_id", "status", "paid_cents", "allowed_cents", "balance_cents"):
            assert row[key] == ("" if c[key] is None else str(c[key]))
    assert sum(c["authorized_cents"] or 0 for c in claims.values()) == 1193415
    assert Counter(c["status"] for c in claims.values()).most_common(2) == [("closed-reimbursed", 103), ("held", 14)]
    assert (csv_rows["C01"]["balance_cents"], csv_rows["C18"]["balance_cents"]) == ("0", "")
    assert (claims["C19"]["revision"], claims["C19"]["authorized_cents"], claims["C19"]["paid_cents"]) == (3, 8000, 8000)
    assert not claims["C18"]["decision_ids"] and claims["C18"]["trip_id"] == "T18B"
    case = next(r for r in read(FINAL / "repair-queue-batch-4.json") if r["subject_id"] == "C18")
    assert case["next_owner"] == "FIN-01"
    assert all(x in case["next_action"] for x in ("100.00", "REQ-C18", "T18B", "revision 2"))
    assert case["next_action"] in (FINAL / "report.md").read_text()


def test_foreign_predecessor_cannot_seal_successor(tmp_path):
    run = tmp_path / "artifacts/runs" / FINAL.name
    shutil.copytree(FINAL, run)
    (run / "batches/batch-2.json").unlink()
    shutil.copy2(ROOT / "snapshot.schema.json", tmp_path)
    b1 = run / "batches/batch-1.json"
    b1.write_text(json.dumps(dict(read(b1), run_id="different-run")))
    with pytest.raises(ValueError, match="identity"):
        batch_two(tmp_path, FINAL.name)
    assert not (run / "batches/batch-2.json").exists()


def test_readable_missing_pages_and_worksheets_have_owned_scope(tmp_path):
    short = tmp_path / "short.pdf"
    writer = PdfWriter()
    writer.add_page(PdfReader(FINAL / "retained/claim-updates.pdf").pages[0])
    with short.open("wb") as output:
        writer.write(output)
    with pytest.raises(ValueError, match="printed page inventory"):
        inventory("claim-updates", short)
    book = load_workbook(FINAL / "retained/registers.xlsx")
    del book["Trips"]
    partial = tmp_path / "partial.xlsx"
    book.save(partial)
    with pytest.raises(ValueError, match="Missing worksheets: Trips"):
        inventory("registers", partial)
    run = tmp_path / "artifacts/runs" / FINAL.name
    shutil.copytree(FINAL, run)
    orig = read(run / "sources.json")
    src = next(x for x in orig["files"] if x["source_id"] == "claim-updates")
    orig["files"].append(dict(src, source_id="updates-missing-pages", status="unavailable",
        path=None, sha256=None, version=None, error="Pages unavailable", locator="printed pages 2–7"))
    (run / "sources.json").write_text(json.dumps(orig))
    assert verify(run) == 5
    with pytest.raises(ValueError, match="updates-missing-pages"):
        require_compatible(run, orig)
