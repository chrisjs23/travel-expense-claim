"""Expected business outcomes from POL-2026.2 and the retained source records."""

import json
import shutil
from pathlib import Path

import pytest

import later_batches
from batch1 import batch_one
from batch2 import batch_two
from first_batch import first_batch
from full_delivery import deliver


ROOT = Path(__file__).resolve().parents[1]
RUN_ID = "run-20261127-stage6-final-replay"


@pytest.fixture(scope="module")
def replay_root(tmp_path_factory):
    root = tmp_path_factory.mktemp("audit")
    relative = Path("artifacts/runs") / RUN_ID
    run = root / relative
    run.mkdir(parents=True)
    shutil.copy2(ROOT / "snapshot.schema.json", root)
    for name in ("sources.json", "replay.json"):
        shutil.copy2(ROOT / relative / name, run)
    shutil.copytree(ROOT / relative / "retained", run / "retained")
    first_batch(root, RUN_ID)
    batch_one(root, RUN_ID)
    batch_two(root, RUN_ID)
    later_batches.apply_batch(root, RUN_ID, 3)
    later_batches.apply_batch(root, RUN_ID, 4)
    return root


@pytest.fixture(scope="module")
def final_state(replay_root):
    path = replay_root / "artifacts/runs" / RUN_ID / "batches/batch-4.json"
    return json.loads(path.read_text())


def claim(state, claim_id):
    return next(row for row in state["claims"] if row["claim_id"] == claim_id)


@pytest.mark.parametrize("claim_id", ["C110", "C111"])
def test_eur_transport_closes_after_authorized_settlement(final_state, claim_id):
    record = claim(final_state, claim_id)
    decisions = {f"D-{claim_id}-1-claim-{role}-1"
                 for role in ("administration", "budget_owner", "supervisor")}
    request = next(row for row in final_state["requests"] if row["request_id"] == f"REQ-{claim_id}")
    assert (request["claim_id"], request["revision"], request["payee"], request["amount_cents"]) == (
        claim_id, 1, "EMP-03", 2500)
    assert set(request["decision_ids"]) == set(record["decision_ids"]) == decisions
    assert {f"F-{claim_id}-accepted", f"F-{claim_id}-1"} <= set(final_state["admitted_event_ids"])
    assert (record["allowed_cents"], record["paid_cents"], record["balance_cents"], record["status"]) == (
        2500, 2500, 0, "closed-reimbursed")


def test_conflicting_settlement_reopens_the_claim(replay_root, monkeypatch):
    load = later_batches.load_registers

    def conflicting_registers(path):
        sheets = load(path)
        redelivery = next(row for row in sheets["Finance activity"]
                          if row["Activity reference"] == "F-C01-1" and row["Arrival batch"] == 4)
        redelivery["Amount (EUR)"] = 101
        return sheets

    monkeypatch.setattr(later_batches, "load_registers", conflicting_registers)
    _, result = later_batches.apply_batch(replay_root, RUN_ID, 4, write=False)
    c01 = claim(result, "C01")
    assert result["admitted_event_ids"].count("F-C01-1") == 1
    assert c01["paid_cents"] == 10000
    conflict = next(issue for issue in result["issues"] if issue["record_id"] == "F-C01-1")
    assert conflict["owner"] == "Finance"
    assert c01["status"] == "held"


def test_exact_refund_redelivered_within_batch_is_idempotent(replay_root, final_state, monkeypatch):
    load = later_batches.load_registers

    def duplicate_refund(path):
        sheets = load(path)
        rows = sheets["Finance activity"]
        refund = next(row for row in rows if row["Activity reference"] == "F-C19-3")
        rows.append(refund.copy())
        return sheets

    monkeypatch.setattr(later_batches, "load_registers", duplicate_refund)
    _, result = later_batches.apply_batch(replay_root, RUN_ID, 4, write=False)
    assert result == final_state


def test_handoff_reports_outstanding_accepted_requests(replay_root, final_state):
    # Every uncancelled request in the final batch is fully paid, including
    # the adjusted C19 obligation after its linked refund.
    for request in final_state["requests"]:
        if request["status"] != "cancelled":
            assert request["amount_cents"] == claim(final_state, request["claim_id"])["paid_cents"]
    held_without_requests = {"C10", "C21", "C25", "C26", "C119"}
    assert held_without_requests.isdisjoint(row["claim_id"] for row in final_state["requests"])
    run = replay_root / "artifacts/runs" / RUN_ID
    report = deliver(run, write=False)[run / "report.md"].decode()
    assert "Outstanding accepted requests: EUR 0.00" in report


def test_filing_findings_and_scoped_exception(replay_root, final_state):
    path = replay_root / "artifacts/runs" / RUN_ID / "batches/batch-1.json"
    first = json.loads(path.read_text())
    for cid in ("C12", "C112"):
        assert "Late filing" in claim(first, cid)["lines"][0]["reason"]
    revised = claim(final_state, "C12")
    assert revised["allowed_cents"] == revised["paid_cents"] == 7000
    assert revised["lines"][0]["filing_findings"] == claim(first, "C12")["lines"][0]["findings"]
    assert revised["lines"][0]["first_submitted_date"] == "2026-09-02"
    assert "before employee payment" in claim(final_state, "C113")["lines"][0]["reason"]


def test_permission_and_clean_zero_entitlement(final_state):
    for trip, expected in (("T02", None), ("T10", "late_permit"), ("T25", "permit_unapproved")):
        assert final_state["permit_reviews"][trip]["finding"] == expected
    for cid in ("C10", "C25"):
        assert claim(final_state, cid)["status"] == "held"
        assert "Permit approval" in claim(final_state, cid)["reason"]
    for cid in ("C15", "C118"):
        row = claim(final_state, cid)
        assert (row["status"], row["paid_cents"], row["next_owner"]) == ("closed-no-payment", 0, None)
    group, = final_state["budget_review"]
    assert (group["allocation_cents"], group["net_settled_cents"],
            group["remaining_commitments_cents"], group["available_cents"]) == (
        2000000, 1403415, 300000, 296585)
