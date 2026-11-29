"""Local payment proposals remain distinct from observed Finance acceptances."""

import json
import shutil
from pathlib import Path

import batch1
import batch2
from first_batch import first_batch


ROOT = Path(__file__).resolve().parents[1]
SOURCE_RUN = ROOT / "artifacts/runs/run-20261128-final-primary"


def scratch_run(tmp_path):
    run_id = "proposal-test"
    run = tmp_path / "artifacts/runs" / run_id
    run.mkdir(parents=True)
    shutil.copy2(ROOT / "snapshot.schema.json", tmp_path / "snapshot.schema.json")
    manifest = json.loads((SOURCE_RUN / "sources.json").read_text())
    manifest["run_id"] = run_id
    (run / "sources.json").write_text(json.dumps(manifest))
    shutil.copytree(SOURCE_RUN / "retained", run / "retained")
    first_batch(tmp_path, run_id)
    return run_id


def proposal(snapshot, claim_id):
    return next(item for item in snapshot["payment_proposals"] if item["claim_id"] == claim_id)


def run_batch(tmp_path, monkeypatch, edit=None):
    run_id = scratch_run(tmp_path)
    original = batch1.load_registers

    if edit:
        def edited(path):
            sheets = original(path)
            edit(sheets)
            return sheets
        monkeypatch.setattr(batch1, "load_registers", edited)

    return batch1.batch_one(tmp_path, run_id, write=False)[1]


def test_proposal_exists_without_acceptance_and_c08_waits(tmp_path, monkeypatch):
    def withhold(sheets):
        sheets["Finance activity"] = [
            row for row in sheets["Finance activity"]
            if row["Activity reference"] != "F-C01-accepted"
        ]

    snapshot = run_batch(tmp_path, monkeypatch, withhold)
    c01 = proposal(snapshot, "C01")
    assert (c01["request_id"], c01["revision"], c01["amount_cents"], c01["payee"],
            c01["currency"], c01["status"], c01["acceptance_event_id"]) == (
        "REQ-C01", 1, 10000, "EMP-01", "EUR", "proposed", None)
    assert len(c01["decision_ids"]) == 3
    assert len(snapshot["requests"]) == 99
    assert all(r["request_id"] != "REQ-C01" for r in snapshot["requests"])
    assert "F-C01-accepted" not in snapshot["admitted_event_ids"]
    assert "REQ-C01" not in snapshot["budget_review"][0]["request_ids"]
    assert all(item["claim_id"] != "C08" for item in snapshot["payment_proposals"])


def test_acceptance_updates_same_local_proposal(tmp_path, monkeypatch):
    snapshot = run_batch(tmp_path, monkeypatch)
    c01 = proposal(snapshot, "C01")
    observed = next(row for row in snapshot["requests"] if row["request_id"] == "REQ-C01")
    assert (c01["status"], c01["acceptance_event_id"]) == ("accepted", "F-C01-accepted")
    assert observed["request_id"] == c01["request_id"]
    assert observed["amount_cents"] == c01["amount_cents"] == 10000
    assert "F-C01-accepted" in snapshot["admitted_event_ids"]


def test_missing_approval_blocks_proposal_and_acceptance(tmp_path, monkeypatch):
    def remove_supervisor(sheets):
        sheets["Review ledger"] = [
            row for row in sheets["Review ledger"]
            if row["Decision reference"] != "D-C01-1-claim-supervisor-1"
        ]

    snapshot = run_batch(tmp_path, monkeypatch, remove_supervisor)
    assert all(item["claim_id"] != "C01" for item in snapshot["payment_proposals"])
    assert all(item["request_id"] != "REQ-C01" for item in snapshot["requests"])
    assert "F-C01-accepted" not in snapshot["admitted_event_ids"]


def test_wrong_acceptance_amount_keeps_proposal_unaccepted(tmp_path, monkeypatch):
    def wrong_amount(sheets):
        row = next(row for row in sheets["Finance activity"]
                   if row["Activity reference"] == "F-C01-accepted")
        row["Obligation (EUR)"] = 101

    snapshot = run_batch(tmp_path, monkeypatch, wrong_amount)
    c01 = proposal(snapshot, "C01")
    assert (c01["status"], c01["acceptance_event_id"], c01["amount_cents"]) == (
        "proposed", None, 10000)
    assert all(row["request_id"] != "REQ-C01" for row in snapshot["requests"])
    issue = next(row for row in snapshot["issues"] if row["record_id"] == "F-C01-accepted")
    assert issue["claim_id"] == "C01"


def test_exact_acceptance_redelivery_does_not_duplicate_request(tmp_path, monkeypatch):
    def duplicate(sheets):
        row = next(row.copy() for row in sheets["Finance activity"]
                   if row["Activity reference"] == "F-C01-accepted")
        sheets["Finance activity"].append(row)

    snapshot = run_batch(tmp_path, monkeypatch, duplicate)
    assert sum(item["request_id"] == "REQ-C01" for item in snapshot["requests"]) == 1
    assert snapshot["admitted_event_ids"].count("F-C01-accepted") == 1
    assert proposal(snapshot, "C01")["acceptance_event_id"] == "F-C01-accepted"


def test_next_batch_accepts_the_existing_local_proposal(tmp_path, monkeypatch):
    run_id = scratch_run(tmp_path)
    original = batch1.load_registers

    def later_acceptance(path):
        sheets = original(path)
        for row in sheets["Finance activity"]:
            if row["Activity reference"] == "F-C01-accepted":
                row["Arrival batch"] = 2
        return sheets

    monkeypatch.setattr(batch1, "load_registers", later_acceptance)
    monkeypatch.setattr(batch2, "load_registers", later_acceptance)
    _, before = batch1.batch_one(tmp_path, run_id)
    _, after = batch2.batch_two(tmp_path, run_id, write=False)
    pending = proposal(before, "C01")
    accepted = proposal(after, "C01")
    assert pending["status"] == "proposed"
    assert dict(pending, status="accepted", acceptance_event_id="F-C01-accepted") == accepted
    assert accepted["prepared_in"] == "batch-1"
    current = next(c for c in after["claims"] if c["claim_id"] == "C01")
    assert (current["status"], current["paid_cents"], current["balance_cents"]) == ("closed-reimbursed", 10000, 0)


def test_ambiguous_c03_merchant_payment_is_held_with_both_transactions(tmp_path, monkeypatch):
    def add_second_settled_payment(sheets):
        original = next(row for row in sheets["Merchant payments"]
                        if row["Expense reference"] == "COST-03")
        duplicate = dict(original, **{"Transaction reference": "M-COST-03-SECOND"})
        sheets["Merchant payments"].append(duplicate)

    snapshot = run_batch(tmp_path, monkeypatch, add_second_settled_payment)
    accepted = {request["claim_id"] for request in snapshot["requests"]}
    assert "C03" not in accepted
    assert "C01" in accepted

    claim = next(item for item in snapshot["claims"] if item["claim_id"] == "C03")
    line = next(item for item in claim["lines"] if item["cost_id"] == "COST-03")
    assert line["status"] == "unresolved"
    assert line["allowed_cents"] is None
    assert set(line["merchant_transaction_ids"]) == {"M-COST-03", "M-COST-03-SECOND"}
    assert "Multiple matching settled merchant transactions" in line["findings"]
    assert line["owner"]
