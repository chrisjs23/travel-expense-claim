"""Retained batch-3/4 correction, cancellation and Finance transitions."""

import hashlib
import json
from copy import deepcopy
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

import later_batches


ROOT = Path(__file__).resolve().parents[1]
RUN_ID = "run-20261127-stage6-final-replay"
RUN = ROOT / "artifacts/runs" / RUN_ID


def state(batch):
    return json.loads((RUN / "batches" / f"batch-{batch}.json").read_text())


def claim(snapshot, claim_id):
    return next(row for row in snapshot["claims"] if row["claim_id"] == claim_id)


def test_later_snapshots_are_source_bound_and_reproducible():
    schema = json.loads((ROOT / "snapshot.schema.json").read_text())
    for batch in (3, 4):
        snapshot = state(batch)
        Draft202012Validator(schema).validate(snapshot)
        for key in ("predecessor", "source_binding"):
            path = RUN / "batches" / snapshot[key]["path"]
            assert hashlib.sha256(path.read_bytes()).hexdigest() == snapshot[key]["sha256"]
        path, computed = later_batches.apply_batch(ROOT, RUN_ID, batch, write=False)
        assert computed == snapshot
        with pytest.raises(FileExistsError):
            later_batches.apply_batch(ROOT, RUN_ID, batch, write=True)
    assert len(state(3)["claims"]) == len(state(4)["claims"]) == 121
    assert len(state(3)["admitted_event_ids"]) == 210
    assert len(state(4)["admitted_event_ids"]) == 219  # F-C01-1 replay is a no-op.
    assert len(set(state(4)["admitted_event_ids"])) == 219


def test_material_revisions_recheck_current_decisions_and_costs():
    first, third, fourth = state(2), state(3), state(4)
    c19_1, c19_2, c19_3 = (claim(s, "C19") for s in (first, third, fourth))
    assert (c19_1["revision"], c19_1["allowed_cents"], c19_1["status"]) == (1, 10000, "closed-reimbursed")
    assert (c19_2["revision"], c19_2["allowed_cents"], c19_2["paid_cents"], c19_2["balance_cents"]) == (2, 8000, 10000, -2000)
    assert c19_2["status"] == "held"
    assert set(c19_1["decision_ids"]) == set(c19_2["superseded_decision_ids"])
    assert set(c19_2["decision_ids"]) == set(c19_3["superseded_decision_ids"])
    assert set(c19_3["decision_ids"]).isdisjoint(c19_2["decision_ids"])
    assert (c19_3["revision"], c19_3["allowed_cents"], c19_3["paid_cents"], c19_3["status"]) == (3, 8000, 8000, "closed-reimbursed")
    assert c19_3["finance_exception"]["cancellation_id"] == "TC019"
    assert claim(third, "C09")["trip_id"] == "T09B"
    assert claim(third, "C09")["revision"] == 2
    assert claim(fourth, "C09")["status"] == "closed-reimbursed"
    assert claim(fourth, "C12")["finance_exception"]["covered_issues"] == "Late filing"
    c24 = claim(fourth, "C24")
    assert [(line["cost_id"], line["allowed_cents"]) for line in c24["lines"]] == [
        ("COST-03", 0), ("COST-24", 5000)]
    assert c24["paid_cents"] == 5000 and claim(fourth, "C03")["paid_cents"] == 20000


def test_finance_refunds_resolutions_and_late_transfer():
    third, fourth = state(3), state(4)
    assert claim(third, "C20")["paid_cents"] == 10000
    assert claim(third, "C20")["status"] == "held"  # Refund alone is insufficient.
    assert claim(fourth, "C20")["status"] == "closed-reimbursed"
    assert claim(third, "C17")["paid_cents"] == 0
    assert claim(fourth, "C17")["status"] == "closed-reimbursed"
    assert claim(third, "C16")["status"] == claim(third, "C120")["status"] == "closed-reimbursed"
    c18 = claim(fourth, "C18")
    assert c18["revision"] == 2 and c18["trip_id"] == "T18B"
    assert c18["paid_cents"] == 10000 and c18["status"] == "held"
    assert next(r for r in fourth["requests"] if r["request_id"] == "REQ-C18")["status"] == "cancelled"
    issues = {row["record_id"]: row for row in fourth["issues"]}
    assert issues["finance-C18-late-transfer"]["owner"] == "Finance"
    assert issues["claim-C18-r2"]["owner"] == "Travel Administration"
    assert "F-C01-1" in fourth["admitted_event_ids"]
    assert claim(fourth, "C01")["paid_cents"] == 10000


def test_business_cancellations_are_separate_and_replay_is_idempotent():
    third, fourth = state(3), state(4)
    three = {row["cancellation_id"]: row for row in third["travel_cancellations"]}
    four = {row["cancellation_id"]: row for row in fourth["travel_cancellations"]}
    assert three["TC019"]["status"] == "confirmed" and three["TC019"]["financial_status"] == "unresolved"
    assert four["TC019"]["financial_status"] == "resolved"
    assert three["TC121"]["financial_status"] == "resolved"
    assert claim(third, "C121")["finance_exception"]["cancellation_id"] == "TC121"
    assert claim(fourth, "C121")["status"] == "closed-reimbursed"
    assert four["TC018"]["financial_status"] == "unresolved"
    assert four["TC122"] == three["TC122"]  # Replayed confirmation has no effect.
    assert four["TC122"]["affected_claim_ids"] == []
    assert not any(x.startswith("TC") for x in fourth["admitted_event_ids"])


def test_conflicting_replay_and_excess_refund_do_not_change_admitted_money(monkeypatch):
    original = later_batches.load_registers
    def changed(path):
        sheets = deepcopy(original(path))
        for row in sheets["Finance activity"]:
            if row["Activity reference"] == "F-C01-1" and row["Arrival batch"] == 4:
                row["Amount (EUR)"] = 101.0
            if row["Activity reference"] == "F-C19-3":
                row["Amount (EUR)"] = 120.0
        return sheets
    monkeypatch.setattr(later_batches, "load_registers", changed)
    _, result = later_batches.apply_batch(ROOT, RUN_ID, 4, write=False)
    assert claim(result, "C01")["paid_cents"] == 10000
    assert claim(result, "C19")["paid_cents"] == 10000
    assert "F-C19-3" not in result["admitted_event_ids"]
    issues = {row["record_id"]: row for row in result["issues"]}
    assert issues["F-C01-1"]["owner"] == "Finance"
    assert issues["F-C19-3"]["owner"] == "Finance"


def test_cancellation_sheet_order_and_orphan_confirmation(monkeypatch):
    original = later_batches.load_registers
    def reversed_rows(path):
        sheets = deepcopy(original(path))
        sheets["Travel cancellations"].reverse()
        return sheets
    monkeypatch.setattr(later_batches, "load_registers", reversed_rows)
    _, reordered = later_batches.apply_batch(ROOT, RUN_ID, 3, write=False)
    assert reordered == state(3)

    def without_initiation(path):
        sheets = reversed_rows(path)
        sheets["Travel cancellations"] = [row for row in sheets["Travel cancellations"]
                                           if row["Cancellation activity reference"] != "TC019-requested"]
        return sheets
    monkeypatch.setattr(later_batches, "load_registers", without_initiation)
    _, orphan = later_batches.apply_batch(ROOT, RUN_ID, 3, write=False)
    assert "TC019" not in {row["cancellation_id"] for row in orphan["travel_cancellations"]}
    assert next(row for row in orphan["issues"] if row["record_id"] == "TC019-confirmed")["owner"] == "Travel Administration"


def test_withdrawal_after_payment_keeps_transfer_and_finance_owner(monkeypatch):
    original = later_batches.read_updates
    def withdrawn(path):
        rows = deepcopy(original(path))
        next(row for row in rows if row["claim_id"] == "C19" and row["revision"] == 2)["status"] = "withdrawn"
        return rows
    monkeypatch.setattr(later_batches, "read_updates", withdrawn)
    _, result = later_batches.apply_batch(ROOT, RUN_ID, 3, write=False)
    changed = claim(result, "C19")
    assert changed["status"] == "withdrawn" and changed["paid_cents"] == 10000
    assert changed["next_owner"] == "Finance"
    assert next(row for row in result["issues"] if row["record_id"] == "finance-C19-withdrawal")["owner"] == "Finance"
