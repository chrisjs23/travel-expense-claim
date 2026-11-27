"""Immutable Finance and business-cancellation replay at the batch-2 boundary."""

import json
from copy import deepcopy
from pathlib import Path

import batch2


ROOT = Path(__file__).resolve().parents[1]
RUN_ID = "run-20261127-stage11-replay"


def claim(snapshot, claim_id):
    return next(item for item in snapshot["claims"] if item["claim_id"] == claim_id)


def test_exact_finance_redelivery_in_batch_is_a_noop(monkeypatch):
    load = batch2.load_registers

    def duplicate(path):
        sheets = deepcopy(load(path))
        rows = sheets["Finance activity"]
        rows.append(next(row.copy() for row in rows
                         if row["Arrival batch"] == 2
                         and row["Activity reference"] == "F-C01-1"))
        return sheets

    monkeypatch.setattr(batch2, "load_registers", duplicate)
    _, actual = batch2.batch_two(ROOT, RUN_ID, write=False)
    expected = json.loads((ROOT / "artifacts/runs" / RUN_ID / "batches/batch-2.json").read_text())
    assert actual == expected


def test_conflicting_finance_redelivery_preserves_money_and_holds_claim(monkeypatch):
    load = batch2.load_registers

    def conflict(path):
        sheets = deepcopy(load(path))
        rows = sheets["Finance activity"]
        original = next(row for row in rows
                        if row["Arrival batch"] == 2 and row["Activity reference"] == "F-C01-1")
        changed = original.copy()
        changed["Amount (EUR)"] = 101
        rows.append(changed)
        return sheets

    monkeypatch.setattr(batch2, "load_registers", conflict)
    _, snapshot = batch2.batch_two(ROOT, RUN_ID, write=False)
    c01 = claim(snapshot, "C01")
    issue = next(item for item in snapshot["issues"] if item["record_id"] == "F-C01-1")
    assert c01["paid_cents"] == 10000
    assert c01["status"] == "held"
    assert (issue["claim_id"], issue["request_id"], issue["owner"]) == (
        "C01", "REQ-C01", "Finance")


def test_exact_cancellation_redelivery_in_batch_is_a_noop(monkeypatch):
    load = batch2.load_registers

    def duplicate(path):
        sheets = deepcopy(load(path))
        rows = sheets["Travel cancellations"]
        rows.append(next(row.copy() for row in rows
                         if row["Arrival batch"] == 2
                         and row["Cancellation activity reference"] == "TC018-confirmed"))
        return sheets

    monkeypatch.setattr(batch2, "load_registers", duplicate)
    _, actual = batch2.batch_two(ROOT, RUN_ID, write=False)
    expected = json.loads((ROOT / "artifacts/runs" / RUN_ID / "batches/batch-2.json").read_text())
    assert actual == expected


def test_conflicting_cancellation_redelivery_holds_affected_claim(monkeypatch):
    load = batch2.load_registers

    def conflict(path):
        sheets = deepcopy(load(path))
        rows = sheets["Travel cancellations"]
        original = next(row for row in rows
                        if row["Arrival batch"] == 2
                        and row["Cancellation activity reference"] == "TC018-requested")
        changed = original.copy()
        changed["Business reason"] = "Conflicting source payload"
        rows.append(changed)
        return sheets

    monkeypatch.setattr(batch2, "load_registers", conflict)
    _, snapshot = batch2.batch_two(ROOT, RUN_ID, write=False)
    issue = next(item for item in snapshot["issues"] if item["record_id"] == "TC018-requested")
    assert issue["cancellation_id"] == "TC018"
    assert claim(snapshot, "C18")["status"] == "held"


def test_acceptance_conflict_stays_with_original_request(monkeypatch):
    import batch1

    load = batch1.load_registers

    def conflict(path):
        sheets = load(path)
        rows = sheets["Finance activity"]
        original = next(row for row in rows if row["Activity reference"] == "F-C01-accepted")
        rows.append(original.copy())
        changed = original.copy()
        changed.update({"Claim reference": "C02", "Request reference": "REQ-C02"})
        rows.append(changed)
        return sheets

    monkeypatch.setattr(batch1, "load_registers", conflict)
    _, result = batch1.batch_one(ROOT, RUN_ID, write=False)
    assert result["admitted_event_ids"].count("F-C01-accepted") == 1
    issue = next(i for i in result["issues"] if i["record_id"] == "F-C01-accepted")
    assert (issue["claim_id"], issue["request_id"]) == ("C01", "REQ-C01")
    assert claim(result, "C01")["status"] == "held"
    assert claim(result, "C02")["status"] == "ready"
