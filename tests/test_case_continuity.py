import case_queue
from case_queue import advance_cases
from repair_queue import build_queue, cost_basis
from step_proof import step_result
import json
from pathlib import Path

from receipts import load_receipts
from updates import read_updates
from workbook import load_registers
from queue_run import _queue


ROOT = Path(__file__).resolve().parents[1]
RETAINED_RUN = ROOT / "artifacts/runs/run-20261129-cancellation-resolution"


def test_case_actions_splits_independent_receipt_and_merchant_facts():
    snapshot = {
        "run_id": "r1", "batch_id": "batch-1", "operational_handoff": "case-actions-v1",
        "claims": [{"claim_id": "C1", "revision": 1, "status": "held", "next_owner": "EMP-1",
                    "lines": [{"cost_id": "COST-1", "status": "unresolved",
                               "reason": "Receipt or settled merchant proof missing",
                               "source_ids": ["initial-claims"]}]}],
        "travel_cancellations": [], "issues": [],
    }
    items = build_queue(snapshot, {"C1": {"employee": "EMP-1"}}, evidence_facts={
        ("C1", "COST-1"): {"receipt": False, "merchant": False,
                            "merchant_transaction_ids": []}})
    assert {item["missing_fact"] for item in items} == {
        "Receipt missing", "Settled merchant payment proof missing"}
    assert all(item["evidence_proof"] == {"receipt": False, "merchant": False,
                                           "merchant_transaction_ids": []} for item in items)


def test_open_cost_fact_carries_across_revision_with_transition_provenance(monkeypatch):
    import case_queue

    monkeypatch.setattr(case_queue, "step_result", lambda *args: None)
    snapshot = {"run_id": "r1", "batch_id": "batch-2", "operational_handoff": "case-actions-v1",
                "claims": [{"claim_id": "C1", "revision": 2, "status": "held", "reason": "Evidence missing",
                            "trip_id": "T1", "lines": []}],
                "travel_cancellations": [], "requests": [], "admitted_event_ids": []}
    proof = {"receipt": True, "merchant": False, "merchant_transaction_ids": []}
    old = {"claim:C1": {"steps": [{"item_id": "claim:C1:r1:line:COST-1:merchant",
                                     "cost_id": "COST-1", "subject_type": "claim", "subject_id": "C1",
                                     "revision": 1, "run_id": "r1", "batch_id": "batch-1",
                                     "status": "open", "opened_in": "batch-1", "source_ids": ["registers"],
                                     "expected_source_ids": ["registers"],
                                     "missing_fact": "Settled merchant payment proof missing",
                                     "reason": "Settled merchant payment proof missing", "owner": "EMP-1",
                                     "next_action": "Supply settled merchant payment proof",
                                     "cost_basis": {"cost_id": "COST-1"},
                                     "evidence_proof": dict(proof, receipt=False)}],
                  "next_owner": "EMP-1"}}
    item = {"item_id": "claim:C1:r2:line:COST-1:merchant", "cost_id": "COST-1",
            "subject_type": "claim", "subject_id": "C1", "revision": 2,
            "run_id": "r1", "batch_id": "batch-2", "status": "open", "source_ids": ["registers"],
            "expected_source_ids": ["registers"], "missing_fact": "Settled merchant payment proof missing",
            "reason": "Settled merchant payment proof missing", "owner": "EMP-1",
            "next_action": "Supply settled merchant payment proof",
            "cost_basis": {"cost_id": "COST-1"}, "evidence_proof": proof}
    cases, changes = advance_cases(snapshot, [item], old,
                                  {"Trips": [], "People": [], "Finance activity": []}, [], {}, {})
    steps = cases["claim:C1"]["steps"]
    assert len([step for step in steps if step["status"] == "open"]) == 1
    assert steps[0]["item_id"] == item["item_id"]
    transition = steps[0]["transition_history"][-1]
    assert (transition["transition"], transition["prior_item_id"], transition["revision_before"]) == (
        "carried", "claim:C1:r1:line:COST-1:merchant", 1)
    assert (transition["run_id"], transition["batch_id"], transition["revision"], transition["source_ids"]) == (
        "r1", "batch-2", 2, ["registers"])
    assert changes


def test_line_step_closes_only_with_one_settled_transaction_matching_the_retained_expense():
    snapshot = json.loads((RETAINED_RUN / "batches/batch-4.json").read_bytes())
    snapshot["operational_handoff"] = "case-actions-v1"
    sheets = load_registers(RETAINED_RUN / "retained/registers.xlsx")
    receipts = load_receipts(RETAINED_RUN / "retained/receipts.pdf")
    claim = next(c for c in snapshot["claims"] if c["claim_id"] == "C08")
    step, = [s for s in _queue(snapshot, sheets, receipts) if s.get("cost_id") == "COST-08"]
    assert step_result(step, snapshot, sheets, [], receipts, {}) is None
    receipt = receipts["COST-08"]
    # A controlled reply for C08. The retained workbook has no transaction for COST-08.
    row = dict(sheets["Merchant payments"][0], **{
        "Transaction reference": "test-C08", "Expense reference": "COST-08", "Trip reference": receipt["trip"],
        "Employee ID": receipt["employee"], "Receipt reference": receipt["receipt_id"], "Currency": receipt["currency"],
        "Gross amount": receipt["gross_amount"], "Payment status": "settled"})
    sheets["Merchant payments"].append(dict(row, **{"Employee ID": "different employee"}))
    claim["revision"] += 1
    assert step_result(step, snapshot, sheets, [], receipts, {}) is None
    sheets["Merchant payments"].append(row)
    result = step_result(step, snapshot, sheets, [], receipts, {})
    assert result["evidence"] == [dict(source_id="registers", reference="test-C08", cost_id="COST-08",
                                       paid_date=row["Paid date"].date().isoformat())]
    sheets["Merchant payments"].append(dict(row, **{"Transaction reference": "second-test-C08"}))
    assert step_result(step, snapshot, sheets, [], receipts, {}) is None


def test_tc121_cost_disposition_waits_for_matched_settlement():
    sheets = load_registers(RETAINED_RUN / "retained/registers.xlsx")
    receipts = load_receipts(RETAINED_RUN / "retained/receipts.pdf")
    updates = read_updates(RETAINED_RUN / "retained/claim-updates.pdf")
    results = []
    previous_step = None
    for batch in (3, 4):
        snapshot = json.loads((RETAINED_RUN / f"batches/batch-{batch}.json").read_text())
        snapshot["operational_handoff"] = "case-actions-v1"
        items = _queue(snapshot, sheets, receipts)
        grouped = case_queue._actions(snapshot, items, sheets)
        if batch == 3:
            step = next(item for item in grouped["claim:C121"]
                        if item["item_id"] == "cancellation:TC121:settlement:REQ-C121")
            previous_step = step
        else:
            step = previous_step
        results.append(step_result(step, snapshot, sheets, updates, receipts, {}))
    assert results[0] is None
    assert results[1] and results[1]["status"] == "completed"
    assert any(entry.get("reference") == "F-C121-1" for entry in results[1]["evidence"])


def test_c18_has_one_late_transfer_disposition_and_keeps_cost_and_revision_facts():
    sheets = load_registers(RETAINED_RUN / "retained/registers.xlsx")
    receipts = load_receipts(RETAINED_RUN / "retained/receipts.pdf")
    updates = read_updates(RETAINED_RUN / "retained/claim-updates.pdf")
    snapshot = json.loads((RETAINED_RUN / "batches/batch-4.json").read_text())
    snapshot["operational_handoff"] = "case-actions-v1"
    items = _queue(snapshot, sheets, receipts)
    grouped = case_queue._actions(snapshot, items, sheets)
    steps = grouped["claim:C18"]
    late = [step for step in steps if step.get("late_transfer_ids")]
    assert len(late) == 1
    assert late[0]["late_transfer_ids"] == ["F-C18-3"]
    assert late[0]["request_id"] == "REQ-C18" and late[0]["revision"] == 1
    assert any(step.get("cancellation_id") == "TC018" and not step.get("late_transfer_ids")
               for step in steps)
    assert {step.get("required_role") for step in steps if step.get("required_role")} == {
        "administration", "budget_owner", "supervisor"}
    previous = json.loads((RETAINED_RUN / "batches/batch-3.json").read_text()).get("repair_cases", {})
    cases, _ = advance_cases(snapshot, items, previous, sheets, updates, receipts, {})
    assert cases["claim:C18"]["next_step_id"] == late[0]["item_id"]
    assert cases["claim:C18"]["next_action"] == (
        "Record the disposition of F-C18-3 on cancelled REQ-C18, revision 1")


def test_c12_late_filing_exception_closes_with_its_cost_scoped_update_proof():
    snapshot = json.loads((RETAINED_RUN / "batches/batch-4.json").read_text())
    snapshot["operational_handoff"] = "case-actions-v1"
    sheets = load_registers(RETAINED_RUN / "retained/registers.xlsx")
    receipts = load_receipts(RETAINED_RUN / "retained/receipts.pdf")
    step = {"item_id": "claim:C12:r1:line:COST-12:late-filing", "run_id": snapshot["run_id"],
            "subject_type": "claim", "subject_id": "C12", "revision": 1, "cost_id": "COST-12",
            "missing_fact": "Late filing requires version-bound Finance exception"}
    c12 = next(c for c in snapshot["claims"] if c["claim_id"] == "C12")
    step["cost_basis"] = cost_basis(c12, c12["lines"][0])
    updates = read_updates(RETAINED_RUN / "retained/claim-updates.pdf")
    result = step_result(step, snapshot, sheets, updates, receipts, {})
    assert result["status"] == "completed"
    assert result["evidence"] == [{"source_id": "claim-updates", "reference": "page-5",
                                   "claim_id": "C12", "revision": 2, "cost_id": "COST-12",
                                   "actor": "FIN-01", "finding": "late_filing"}]
    # Keeping the cost ID while replacing its amount makes this a different expense basis.
    step["cost_basis"]["claimed_amount"] = "65.00"
    replaced = step_result(step, snapshot, sheets, updates, receipts, {})
    assert replaced["status"] == "superseded"
    assert replaced["evidence"] == [dict(source_id="claim-updates", reference="page-5", claim_id="C12",
                                         revision=2, prior_revision=1, cost_id="COST-12")]
