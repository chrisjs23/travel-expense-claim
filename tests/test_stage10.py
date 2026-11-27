"""Regression cases for Finance reconciliation and independent cancellations."""

import json
import shutil
from pathlib import Path

import pytest

import later_batches
from updates import read_updates
from workbook import load_registers
from receipts import load_receipts


ROOT = Path(__file__).resolve().parents[1]
RUN_ID = "run-20261127-stage9-replay"
RUN = ROOT / "artifacts/runs" / RUN_ID


@pytest.fixture
def replay_root(tmp_path):
    root = tmp_path
    relative = Path("artifacts/runs") / RUN_ID
    run = root / relative
    run.mkdir(parents=True)
    shutil.copy2(ROOT / "snapshot.schema.json", root)
    shutil.copy2(RUN / "sources.json", run)
    shutil.copytree(RUN / "retained", run / "retained")
    shutil.copytree(RUN / "batches", run / "batches")
    return root


def claim(snapshot, claim_id):
    return next(row for row in snapshot["claims"] if row["claim_id"] == claim_id)


def test_requested_trip_cancellation_holds_approved_claim(replay_root, monkeypatch):
    load = later_batches.load_registers

    def without_confirmation(path):
        sheets = load(path)
        sheets["Travel cancellations"] = [
            row for row in sheets["Travel cancellations"]
            if row["Cancellation activity reference"] != "TC019-confirmed"
        ]
        return sheets

    monkeypatch.setattr(later_batches, "load_registers", without_confirmation)
    _, snapshot = later_batches.apply_batch(replay_root, RUN_ID, 3, write=False)

    cancellation = next(row for row in snapshot["travel_cancellations"]
                        if row["cancellation_id"] == "TC019")
    c19 = claim(snapshot, "C19")
    assert cancellation["status"] == "requested"
    assert set(c19["decision_ids"]) >= {
        "D-C19-2-claim-administration-3",
        "D-C19-2-claim-budget_owner-3",
        "D-C19-2-claim-supervisor-3",
    }
    assert c19["status"] == "held"
    assert c19["next_owner"] == cancellation["next_owner"] == "SUP-01"
    assert "TC019" in c19["reason"]


def test_exact_same_batch_cancellation_redelivery_is_idempotent(replay_root, monkeypatch):
    load = later_batches.load_registers

    def duplicate_request(path):
        sheets = load(path)
        requested = next(row for row in sheets["Travel cancellations"]
                         if row["Cancellation activity reference"] == "TC019-requested")
        sheets["Travel cancellations"].append(requested.copy())
        return sheets

    monkeypatch.setattr(later_batches, "load_registers", duplicate_request)
    _, snapshot = later_batches.apply_batch(replay_root, RUN_ID, 3, write=False)

    tc019 = next(row for row in snapshot["travel_cancellations"]
                 if row["cancellation_id"] == "TC019")
    assert tc019["admitted_cancellation_event_ids"] == [
        "TC019-requested", "TC019-confirmed"
    ]
    assert sum(row["record_id"] == "TC019-requested" for row in snapshot["issues"]) == 0


def test_prior_cost_is_excluded_only_when_prior_obligation_exists():
    run = RUN
    manifest = json.loads((run / "sources.json").read_text())
    files = {row["source_id"]: run / row["path"] for row in manifest["files"]}
    sheets = load_registers(files["registers"])
    receipts = load_receipts(files["receipts"])
    updates = read_updates(files["claim-updates"])
    update = next(row for row in updates if row["claim_id"] == "C24")
    line = next(row for row in update["lines"] if row["cost_id"] == "COST-03")
    trip = next(row for row in sheets["Trips"] if row["Trip reference"] == "T03")
    person = next(row for row in sheets["People"] if row["Employee ID"] == update["employee_id"])
    snapshot = json.loads((run / "batches/batch-2.json").read_text())
    prior = claim(snapshot, "C03")
    claims = {"C03": prior}

    # Keep the earlier calculation but model the case where it was never
    # accepted, committed, or paid to test the obligation gate.
    assert prior["lines"][0]["allowed_cents"] == 20000
    prior["paid_cents"] = 0
    result = later_batches._line(update, line, trip, person, sheets, receipts, claims, [])

    assert result["status"] == "supported"
    assert result["allowed_cents"] == 20000


def test_resolution_for_prior_revision_cannot_close_correction(replay_root, monkeypatch):
    load = later_batches.load_registers

    def earlier_resolution(path):
        sheets = load(path)
        row = next(r for r in sheets["Finance activity"] if r["Activity reference"] == "F-C19-4")
        row["Arrival batch"] = 3
        return sheets

    monkeypatch.setattr(later_batches, "load_registers", earlier_resolution)
    run = replay_root / "artifacts/runs" / RUN_ID
    (run / "batches/batch-3.json").unlink()
    later_batches.apply_batch(replay_root, RUN_ID, 3)
    _, result = later_batches.apply_batch(replay_root, RUN_ID, 4, write=False)
    c19 = claim(result, "C19")
    assert (c19["revision"], c19["balance_cents"], c19["status"]) == (3, 0, "held")
    assert next(c for c in result["travel_cancellations"]
                if c["cancellation_id"] == "TC019")["financial_status"] == "unresolved"
