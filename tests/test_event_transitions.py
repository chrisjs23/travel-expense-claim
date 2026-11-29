import json
import shutil
from pathlib import Path
from datetime import datetime

import batch2
import batch1
from batch1 import batch_one
from first_batch import first_batch
import later_batches
from verify_run import _verify_proposals


ROOT = Path(__file__).resolve().parents[1]
RUN_ID = "run-20261128-repair-cases"
RUN = ROOT / "artifacts/runs" / RUN_ID


def modern_run(tmp_path, run_id):
    run = tmp_path / "artifacts/runs" / run_id
    run.parent.mkdir(parents=True)
    run.mkdir()
    shutil.copytree(RUN / "retained", run / "retained")
    source = json.loads((RUN / "sources.json").read_text())
    source["run_id"] = run_id
    registers = next(item for item in source["files"] if item["source_id"] == "registers")
    registers["http_last_modified"] = None
    registers["http_etag"] = None
    registers["version"] = registers["business_version"]
    (run / "sources.json").write_text(json.dumps(source, indent=2) + "\n")
    shutil.copy2(ROOT / "snapshot.schema.json", tmp_path / "snapshot.schema.json")
    return run


def test_late_cancellation_initiation_retries_confirmation_and_reconciles_finance(tmp_path, monkeypatch):
    run_id = "run-test-modern-transitions"
    run = modern_run(tmp_path, run_id)

    first_batch(tmp_path, run_id)
    batch_one(tmp_path, run_id)
    batch_two_load = batch2.load_registers

    def deliver_confirmation_early(path):
        sheets = batch_two_load(path)
        for row in sheets["Travel cancellations"]:
            if row["Cancellation reference"] == "TC019" and row["Action"] == "confirmed":
                row["Arrival batch"] = 2
        return sheets

    monkeypatch.setattr(batch2, "load_registers", deliver_confirmation_early)
    batch2.batch_two(tmp_path, run_id)
    later_load = later_batches.load_registers

    def deliver_late_initiation(path):
        sheets = later_load(path)
        for row in sheets["Travel cancellations"]:
            if row["Cancellation reference"] == "TC019" and row["Action"] == "requested":
                row["Arrival batch"] = 4
        return sheets

    monkeypatch.setattr(later_batches, "load_registers", deliver_late_initiation)
    _, batch_three = later_batches.apply_batch(tmp_path, run_id, 3)
    assert "TC019" not in {row["cancellation_id"] for row in batch_three["travel_cancellations"]}
    assert next(row for row in batch_three["issues"]
                if row["record_id"] == "TC019-confirmed")["owner"] == "Travel Administration"

    _, batch_four = later_batches.apply_batch(tmp_path, run_id, 4)
    cancellation = next(row for row in batch_four["travel_cancellations"]
                        if row["cancellation_id"] == "TC019")
    assert cancellation["status"] == "confirmed"
    assert cancellation["admitted_cancellation_event_ids"] == ["TC019-requested", "TC019-confirmed"]
    assert "TC019-confirmed" not in {row["record_id"] for row in batch_four["issues"]}

    claims = {row["claim_id"]: row for row in batch_four["claims"]}
    assert (claims["C17"]["status"], claims["C17"]["paid_cents"]) == ("closed-reimbursed", 10000)
    assert (claims["C18"]["status"], claims["C18"]["paid_cents"], claims["C18"]["balance_cents"]) == (
        "held", 10000, None)


def test_batch_two_rejects_finance_activity_after_local_case_clock(tmp_path, monkeypatch):
    run_id = "run-test-case-clock"
    modern_run(tmp_path, run_id)
    first_batch(tmp_path, run_id)
    batch_one(tmp_path, run_id)
    load = batch2.load_registers

    def late_finance(path):
        sheets = load(path)
        event = next(row for row in sheets["Finance activity"] if row["Activity reference"] == "F-C17-1")
        event["Activity time (UTC)"] = event["Activity time (UTC)"].replace(
            month=11, day=16, hour=0, minute=0)
        return sheets

    monkeypatch.setattr(batch2, "load_registers", late_finance)
    _, result = batch2.batch_two(tmp_path, run_id, write=False)
    assert "F-C17-1" not in result["admitted_event_ids"]
    assert next(row for row in result["requests"] if row["request_id"] == "REQ-C17")["status"] == "accepted"
    issue = next(row for row in result["issues"] if row["record_id"] == "F-C17-1")
    assert issue["owner"] == "Finance"


def test_batch_one_does_not_admit_acceptance_after_local_case_clock(tmp_path, monkeypatch):
    run_id = "run-test-batch-one-clock"
    modern_run(tmp_path, run_id)
    first_batch(tmp_path, run_id)
    load = batch1.load_registers

    def late_acceptance(path):
        sheets = load(path)
        event = next(row for row in sheets["Finance activity"]
                     if row["Activity reference"] == "F-C01-accepted")
        event["Activity time (UTC)"] = datetime(2026, 11, 16, 0, 0)
        return sheets

    monkeypatch.setattr(batch1, "load_registers", late_acceptance)
    _, result = batch_one(tmp_path, run_id, write=False)
    assert "F-C01-accepted" not in result["admitted_event_ids"]
    proposal = next(row for row in result["payment_proposals"] if row["claim_id"] == "C01")
    assert proposal["status"] == "proposed"
    assert next(row for row in result["issues"]
                if row["record_id"] == "F-C01-accepted")["owner"] == "Finance"


def test_terminal_revision_with_live_transfer_stays_in_finance_reconciliation(tmp_path, monkeypatch):
    run_id = "run-test-terminal-finance"
    modern_run(tmp_path, run_id)
    first_batch(tmp_path, run_id)
    batch_one(tmp_path, run_id)
    batch2.batch_two(tmp_path, run_id)
    read = later_batches.read_updates

    def withdraw_after_payment(path):
        updates = read(path)
        next(row for row in updates if row["claim_id"] == "C19" and row["revision"] == 2)["status"] = "withdrawn"
        return updates

    monkeypatch.setattr(later_batches, "read_updates", withdraw_after_payment)
    _, result = later_batches.apply_batch(tmp_path, run_id, 3, write=False)
    c19 = next(row for row in result["claims"] if row["claim_id"] == "C19")
    assert (c19["status"], c19["paid_cents"], c19["next_owner"]) == ("held", 10000, "FIN-01")
    assert next(row for row in result["issues"]
                if row["record_id"] == "finance-C19-terminal-obligation")["owner"] == "Finance"


def test_c18_late_transfer_needs_request_and_transfer_linked_finance_disposition(tmp_path, monkeypatch):
    run_id = "run-test-c18-disposition"
    modern_run(tmp_path, run_id)
    first_batch(tmp_path, run_id)
    batch_one(tmp_path, run_id)
    batch2.batch_two(tmp_path, run_id)
    later_batches.apply_batch(tmp_path, run_id, 3)
    later_batches.apply_batch(tmp_path, run_id, 4)
    load = later_batches.load_registers
    original_reference = {"value": "F-C01-1"}
    finance_actor = {"value": "FIN-02"}

    def finance_disposition(path):
        sheets = load(path)
        sheets["Finance activity"].append({
            "Activity reference": "F-C18-4", "Arrival batch": 5,
            "Activity type": "resolution", "Request reference": "REQ-C18",
            "Claim reference": "C18", "Finance officer": finance_actor["value"],
            "Payee ID": "EMP-01", "Currency": "EUR", "Amount (EUR)": None,
            "Original activity reference": original_reference["value"], "Obligation (EUR)": 100.0,
            "Reason": "Finance disposition of the late transfer",
            "Activity time (UTC)": datetime(2026, 9, 15, 12, 0),
        })
        return sheets

    monkeypatch.setattr(later_batches, "load_registers", finance_disposition)
    _, unlinked = later_batches.apply_batch(tmp_path, run_id, 5, write=False)
    assert "F-C18-4" not in unlinked["admitted_event_ids"]
    assert "finance-C18-late-transfer" in {row["record_id"] for row in unlinked["issues"]}

    original_reference["value"] = "F-C18-3"
    _, wrong_actor = later_batches.apply_batch(tmp_path, run_id, 5, write=False)
    assert "F-C18-4" not in wrong_actor["admitted_event_ids"]

    finance_actor["value"] = "FIN-01"
    _, result = later_batches.apply_batch(tmp_path, run_id, 5, write=False)
    request = next(row for row in result["requests"] if row["request_id"] == "REQ-C18")
    assert (request["employee_id"], request["finance_officer"]) == ("EMP-01", "FIN-01")
    assert "resolution_revision" not in request and "resolution_event_id" not in request
    assert request["finance_dispositions"] == [dict(
        event_id="F-C18-3", disposition_event_id="F-C18-4", amount_cents=10000,
        source_id="registers")]
    assert "finance-C18-late-transfer" not in {row["record_id"] for row in result["issues"]}
    c18 = next(row for row in result["claims"] if row["claim_id"] == "C18")
    assert c18["authorized_cents"] is None
    assert (c18["status"], c18["paid_cents"], c18["balance_cents"]) == ("held", 10000, None)

    steps = {s["item_id"]: s for s in result["repair_cases"]["claim:C18"]["steps"]}
    disposition, = [s for s in steps.values() if s.get("late_transfer_ids")]
    assert disposition["item_id"] == "issue:finance-C18-late-transfer"
    assert disposition["status"] == "completed" and disposition["ended_in"] == "batch-5"
    assert disposition["evidence"][0]["original_transfer"] == "F-C18-3"
    assert disposition["evidence"][0]["reference"] == "F-C18-4"
    assert steps["cancellation:TC018:cancellation-TC018-costs"]["status"] == "open"
    assert all(s["status"] == "open" for s in steps.values() if s.get("required_role"))


def test_same_batch_cancellation_retains_earlier_accepted_commitment(tmp_path, monkeypatch):
    run_id = "run-test-accepted-before-cancellation"
    modern_run(tmp_path, run_id)
    first_batch(tmp_path, run_id)
    load = batch1.load_registers

    def bring_cancellation_forward(path):
        sheets = load(path)
        for event in sheets["Travel cancellations"]:
            if event["Cancellation reference"] == "TC018":
                event["Arrival batch"] = 1
        return sheets

    monkeypatch.setattr(batch1, "load_registers", bring_cancellation_forward)
    _, state = batch_one(tmp_path, run_id)
    process = next(c for c in state["travel_cancellations"] if c["cancellation_id"] == "TC018")
    assert process["original_request_ids"] == ["REQ-C18"]
    finance, = process["request_finances"]
    assert finance["event_ids"] == ["F-C18-accepted"]
    assert finance["outstanding_cents"] == finance["accepted_cents"] == 10000
    c18 = next(c for c in state["claims"] if c["claim_id"] == "C18")
    assert c18["authorized_cents"] is None and c18["decision_ids"] == []
    assert c18["superseded_decision_ids"] == finance["decision_ids"]

    sheets = batch1.load_registers(tmp_path / "artifacts/runs" / run_id / "retained/registers.xlsx")
    requests = {row["request_id"]: row for row in state["requests"]}
    finance_rows = {row["Activity reference"]: row for row in sheets["Finance activity"]}
    review_rows = {row["Decision reference"]: row for row in sheets["Review ledger"]}
    review_packets = {row["Decision reference"]: row for row in sheets["Review packets"]}
    _verify_proposals(state, [], requests, finance_rows, review_rows, review_packets)
