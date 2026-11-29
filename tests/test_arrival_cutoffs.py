"""Independently seal one delayed fact and one withheld fact against retained workbooks."""

import hashlib
import json
import shutil
from pathlib import Path

import pytest
from openpyxl import load_workbook

from batch1 import batch_one
from batch2 import batch_two
from first_batch import first_batch
from later_batches import apply_batch


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "artifacts/runs/run-20261128-cost-eligibility"


def seal_fixture(root, tab, record_id, arrival, through):
    run = root / "artifacts/runs" / root.name
    run.mkdir(parents=True)
    shutil.copytree(SOURCE / "retained", run / "retained")
    shutil.copy2(ROOT / "snapshot.schema.json", root)
    path = run / "retained/registers.xlsx"
    workbook = load_workbook(path)
    sheet = workbook[tab]
    headers = [cell.value for cell in sheet[5]]
    matches = [row for row in sheet.iter_rows(min_row=6) if row[0].value == record_id]
    row, = matches
    if arrival is None:
        sheet.delete_rows(row[0].row)
    else:
        row[headers.index("Arrival batch")].value = arrival
    workbook.save(path)
    workbook.close()
    manifest = json.loads((SOURCE / "sources.json").read_bytes())
    manifest["run_id"] = run.name
    registers = next(item for item in manifest["files"] if item["source_id"] == "registers")
    registers["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    (run / "sources.json").write_text(json.dumps(manifest, indent=2) + "\n")
    first_batch(root, run.name)
    states = []
    for batch in range(1, through + 1):
        if batch == 1:
            _, state = batch_one(root, run.name)
        elif batch == 2:
            _, state = batch_two(root, run.name)
        else:
            _, state = apply_batch(root, run.name, batch)
        states.append(state)
    return states


def business_state(state):
    # Two independent seals bind to different run IDs, also recorded on each repair transition.
    def normalize(value):
        if isinstance(value, list):
            return [normalize(v) for v in value]
        if isinstance(value, dict):
            if "run_id" in value:
                assert value["run_id"] == state["run_id"]
            return {key: normalize(v) for key, v in value.items() if key != "run_id"}
        return value

    return normalize({k: v for k, v in state.items() if k not in ("source_binding", "predecessor", "intake_workpaper")})


def claim(state, cid):
    return next(c for c in state["claims"] if c["claim_id"] == cid)


@pytest.mark.parametrize("tab,event,arrival", [
    ("Review ledger", "D-C21-1-claim-budget_owner-1", 2),
    ("Finance activity", "F-C17-1", 3),
    ("Finance activity", "F-C20-2", 4),
    ("Travel cancellations", "TC122-requested", 2),
])
def test_delayed_fact_matches_withheld_state_until_arrival(tmp_path, tab, event, arrival):
    withheld = seal_fixture(tmp_path / "withheld", tab, event, None, arrival)
    delayed = seal_fixture(tmp_path / "delayed", tab, event, arrival, arrival)
    for a, b in zip(withheld[:-1], delayed[:-1]):
        assert a["source_binding"] != b["source_binding"]
        assert business_state(a) == business_state(b)
    before, after = delayed[-2:]
    control = withheld[-1]
    assert claim(after, "C02") == claim(control, "C02")
    if tab == "Review ledger":
        assert event not in claim(before, "C21")["decision_ids"]
        assert "return_review" not in claim(control, "C21")
        assert claim(after, "C21")["return_review"]["decision_id"] == event
    elif tab == "Travel cancellations":
        assert not any(c["cancellation_id"] == "TC122" for c in before["travel_cancellations"])
        assert not any(c["cancellation_id"] == "TC122" for c in control["travel_cancellations"])
        cancellation = next(c for c in after["travel_cancellations"] if c["cancellation_id"] == "TC122")
        assert cancellation["admitted_cancellation_event_ids"] == [event, "TC122-confirmed"]
    else:
        assert event not in before["admitted_event_ids"] and event not in control["admitted_event_ids"]
        assert event in after["admitted_event_ids"]
        if event == "F-C17-1":
            assert "F-C17-2" not in control["admitted_event_ids"]
            assert after["admitted_event_ids"].index(event) < after["admitted_event_ids"].index("F-C17-2")
            assert claim(after, "C17")["paid_cents"] == 0
        else:
            assert claim(control, "C20")["paid_cents"] == claim(before, "C20")["paid_cents"] == 11000
            assert claim(after, "C20")["paid_cents"] == 10000
            assert claim(after, "C20")["status"] == "closed-reimbursed"
