import csv
import io
import json
from pathlib import Path

import pytest

from claims_csv import FIELDS, render_claims, write_claims


ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT / "artifacts/runs/run-20261127-stage6-final-replay/batches/batch-4.json"


def read_rows(text):
    return list(csv.DictReader(io.StringIO(text, newline="")))


def test_actual_final_snapshot_renders_all_claims_and_unknowns():
    snapshot = json.loads(SNAPSHOT.read_text())
    rendered = render_claims(snapshot)
    rows = read_rows(rendered)
    assert tuple(next(csv.reader(io.StringIO(rendered)))) == FIELDS
    assert len(rows) == 121

    by_id = {row["claim_id"]: row for row in rows}
    assert by_id["C01"]["balance_cents"] == "0"
    assert by_id["C01"]["next_owner"] == ""
    assert by_id["C110"]["allowed_cents"] == ""
    assert by_id["C110"]["paid_cents"] == "2500"
    assert by_id["C110"]["balance_cents"] == ""
    assert by_id["C18"]["revision"] == "2"
    assert by_id["C18"]["trip_id"] == "T18B"
    assert by_id["C18"]["paid_cents"] == "10000"


def test_rendering_is_deterministic_and_preserves_snapshot_order():
    snapshot = json.loads(SNAPSHOT.read_text())
    rendered = render_claims(snapshot)
    assert render_claims(snapshot) == rendered
    rows = read_rows(rendered)
    assert [row["claim_id"] for row in rows] == [row["claim_id"] for row in snapshot["claims"]]


def test_write_claims_refuses_to_overwrite(tmp_path):
    snapshot = json.loads(SNAPSHOT.read_text())
    target = tmp_path / "claims.csv"
    assert write_claims(target, snapshot) == target
    expected = render_claims(snapshot)
    assert target.read_text() == expected
    with pytest.raises(FileExistsError):
        write_claims(target, snapshot)
    assert target.read_text() == expected
