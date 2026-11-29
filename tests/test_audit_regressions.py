"""Expected business outcomes from POL-2026.2 and the retained source records."""

import csv
import json
import shutil
from io import StringIO
from pathlib import Path

import pytest

import later_batches
from batch1 import batch_one
from batch2 import batch_two
from first_batch import first_batch
from full_delivery import deliver
from verify_run import verify_run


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


def test_balances_follow_current_authority_and_flag_unresolved_work(replay_root, final_state):
    run = replay_root / "artifacts/runs" / RUN_ID
    verify_run(replay_root, RUN_ID)
    outputs = deliver(run, write=False)
    rows = {row["claim_id"]: row for row in csv.DictReader(StringIO(outputs[run / "claims.csv"].decode()))}
    assert (rows["C01"]["balance_cents"], rows["C01"]["status"]) == ("0", "closed-reimbursed")
    assert (rows["C18"]["balance_cents"], rows["C18"]["paid_cents"], rows["C18"]["status"]) == ("", "10000", "held")
    assert rows["C119"]["balance_cents"] == ""
    assert claim(final_state, "C18")["balance_cents"] is None
    assert claim(final_state, "C19")["balance_cents"] == 0  # resolution binds original request to r3
    second = json.loads((run / "batches/batch-2.json").read_bytes())
    assert claim(second, "C16")["balance_cents"] == 6000
    assert claim(second, "C20")["balance_cents"] == -1000
    report = outputs[run / "report.md"].decode()
    assert "14 claims have a blank balance" in report
    assert "FIN-01" in report and "finance-C18-late-transfer" in report


def test_later_claim_never_proposes_the_earlier_paid_cost_again(final_state):
    proposals = {p["request_id"]: p for p in final_state["payment_proposals"]}
    original, later = proposals["REQ-C03"], proposals["REQ-C24"]
    assert (original["prepared_in"], original["cost_ids"], original["amount_cents"]) == (
        "batch-1", ["COST-03"], 20000)
    assert (later["prepared_in"], later["cost_ids"], later["amount_cents"]) == (
        "batch-3", ["COST-24"], 5000)
    assert later["acceptance_event_id"] == "F-C24-accepted"
    assert claim(final_state, "C24")["lines"][0]["prior_request_id"] == original["request_id"]


def test_original_c19_revision_three_closes_against_net_payment_and_resolution(final_state):
    c19 = claim(final_state, "C19")
    request, = [row for row in final_state["requests"] if row["claim_id"] == "C19"]
    tc019 = next(row for row in final_state["travel_cancellations"]
                 if row["cancellation_id"] == "TC019")
    assert c19["revision"] == 3
    assert set(c19["decision_ids"]) == {f"D-C19-3-claim-{role}-4" for role in
                                       ("administration", "budget_owner", "supervisor")}
    assert (request["request_id"], request["resolution_event_id"]) == ("REQ-C19", "F-C19-4")
    assert (request["revision"], request["amount_cents"], request["resolution_revision"]) == (1, 8000, 3)
    assert {"F-C19-1", "F-C19-3", "F-C19-4"} <= set(final_state["admitted_event_ids"])
    assert (c19["paid_cents"], c19["authorized_cents"], c19["balance_cents"], c19["status"]) == (
        8000, 8000, 0, "closed-reimbursed")
    assert tc019["financial_status"] == "resolved"


def _run_isolated_c19_batch4(replay_root, monkeypatch, alter):
    load = later_batches.load_registers

    def altered_registers(path):
        sheets = load(path)
        alter(sheets)
        return sheets

    monkeypatch.setattr(later_batches, "load_registers", altered_registers)
    _, result = later_batches.apply_batch(replay_root, RUN_ID, 4, write=False)
    return result


def _assert_c19_held_and_tc019_unresolved(result, expected_paid_cents):
    c19 = claim(result, "C19")
    tc019 = next(row for row in result["travel_cancellations"]
                 if row["cancellation_id"] == "TC019")
    assert c19["status"] == "held"
    assert c19["paid_cents"] == expected_paid_cents
    assert tc019["financial_status"] == "unresolved"


def test_c19_supervisor_packet_mismatch_removes_current_authorization(replay_root, monkeypatch):
    def alter(sheets):
        packet = next(row for row in sheets["Review packets"]
                      if row["Decision reference"] == "D-C19-3-claim-supervisor-4")
        packet["Business purpose"] = "Mismatched purpose"

    result = _run_isolated_c19_batch4(replay_root, monkeypatch, alter)
    _assert_c19_held_and_tc019_unresolved(result, 8000)
    c19 = claim(result, "C19")
    assert c19["authorized_cents"] is None
    assert "supervisor" in c19["missing_review_roles"]


def test_isolated_c19_refund_link_to_other_transfer_keeps_eur100(replay_root, monkeypatch):
    def alter(sheets):
        refund = next(row for row in sheets["Finance activity"]
                      if row["Activity reference"] == "F-C19-3")
        refund["Original activity reference"] = "F-C01-1"

    result = _run_isolated_c19_batch4(replay_root, monkeypatch, alter)
    _assert_c19_held_and_tc019_unresolved(result, 10000)


def test_isolated_c19_omitted_refund_row_keeps_eur100(replay_root, monkeypatch):
    def alter(sheets):
        sheets["Finance activity"][:] = [
            row for row in sheets["Finance activity"]
            if row["Activity reference"] != "F-C19-3"
        ]

    result = _run_isolated_c19_batch4(replay_root, monkeypatch, alter)
    _assert_c19_held_and_tc019_unresolved(result, 10000)
    assert "refund linked to the original transfer" in claim(result, "C19")["reason"]


def test_isolated_c19_omitted_resolution_keeps_finance_unresolved(replay_root, monkeypatch):
    def alter(sheets):
        sheets["Finance activity"][:] = [
            row for row in sheets["Finance activity"]
            if row["Activity reference"] != "F-C19-4"
        ]

    result = _run_isolated_c19_batch4(replay_root, monkeypatch, alter)
    _assert_c19_held_and_tc019_unresolved(result, 8000)


def test_c19_supervisor_approval_before_cancellation_is_not_current(replay_root, monkeypatch):
    def alter(sheets):
        decision = next(row for row in sheets["Review ledger"]
                        if row["Decision reference"] == "D-C19-3-claim-supervisor-4")
        decision["Decision time (UTC)"] = decision["Decision time (UTC)"].replace(
            year=2026, month=9, day=12, hour=8, minute=0, second=0, microsecond=0)
        packet = next(row for row in sheets["Review packets"]
                      if row["Decision reference"] == "D-C19-3-claim-supervisor-4")
        packet["Travel cancellation references"] = "TC019"

    result = _run_isolated_c19_batch4(replay_root, monkeypatch, alter)
    _assert_c19_held_and_tc019_unresolved(result, 8000)
    c19 = claim(result, "C19")
    assert c19["authorized_cents"] is None
    assert "supervisor" in c19["missing_review_roles"]


def test_paid_cost_keeps_cancellation_finding_through_disposition(replay_root, final_state):
    run = replay_root / "artifacts/runs" / RUN_ID / "batches"
    for cid, cancel_id, pending_batch, disposition_page in (("C19", "TC019", 3, 7), ("C121", "TC121", 2, 6)):
        pending = claim(json.loads((run / f"batch-{pending_batch}.json").read_bytes()), cid)
        settled = claim(final_state, cid)
        original = pending["lines"][0]["cancellation_findings"][cancel_id]
        assert original == dict(finding="travel_cancellation", trip_revision=1,
                                confirmation_event_id=cancel_id + "-confirmed",
                                merchant_payment_id="M-" + pending["lines"][0]["cost_id"], disposition_page=None)
        assert settled["lines"][0]["cancellation_findings"][cancel_id] == dict(original, disposition_page=disposition_page)
        assert settled["finance_exception"]["reason"]
        assert settled["lines"][0]["first_submitted_date"] == pending["lines"][0]["first_submitted_date"]


@pytest.mark.parametrize(("event_id", "invalid_time", "paid"), [
    ("F-C19-3", "2026-09-11T11:00:00", 10000),  # refund before original settlement
    ("F-C19-3", "2026-11-15T23:00:00", 10000),  # following local day in Amsterdam
    ("F-C19-4", "2026-09-13T08:00:00", 8000),  # resolution before cancellation confirmation
])
def test_c19_finance_time_must_support_reconciliation(replay_root, monkeypatch, event_id, invalid_time, paid):
    from datetime import datetime

    def alter(sheets):
        event = next(row for row in sheets["Finance activity"] if row["Activity reference"] == event_id)
        event["Activity time (UTC)"] = datetime.fromisoformat(invalid_time)

    state = _run_isolated_c19_batch4(replay_root, monkeypatch, alter)
    _assert_c19_held_and_tc019_unresolved(state, paid)
    assert event_id not in state["admitted_event_ids"]
    assert any(issue["record_id"] == event_id and issue["owner"] == "Finance" for issue in state["issues"])


def test_c19_rechecks_employee_payment_proof_on_the_revised_cost(replay_root, monkeypatch):
    def alter(sheets):
        sheets["Merchant payments"] = [row for row in sheets["Merchant payments"]
                                      if row["Expense reference"] != "COST-19"]

    state = _run_isolated_c19_batch4(replay_root, monkeypatch, alter)
    _assert_c19_held_and_tc019_unresolved(state, 8000)
    revised = claim(state, "C19")
    assert revised["lines"][0]["status"] == "unresolved"
    assert revised["allowed_cents"] is None and revised["authorized_cents"] is None


def test_repair_case_owner_and_individual_proof_across_batches(replay_root):
    run = replay_root / "artifacts/runs" / RUN_ID
    outputs = deliver(run, write=False)
    cases = [{case["case_id"]: case for case in json.loads(outputs[run / f"repair-queue-batch-{n}.json"])}
             for n in range(1, 5)]
    history = json.loads(outputs[run / "repair-queue-history.json"])
    for number, batch in enumerate(cases):
        assert history[number]["open_case_count"] == len(batch)
        for case in batch.values():
            active = [s for s in case["steps"] if s["status"] == "open"]
            next_step, = [s for s in active if s["item_id"] == case["next_step_id"]]
            assert next_step["owner"] == case["next_owner"]
            assert case["open_step_count"] == len(active)
    first, second = (cases[n]["claim:C121"] for n in (0, 1))
    assert first["cancellation_ids"] == second["cancellation_ids"] == ["TC121"]
    assert (first["next_owner"], second["next_owner"]) == ("SUP-01", "FIN-01")
    confirmed, = [s for s in second["steps"] if s["status"] == "completed"]
    assert confirmed["evidence"] == [dict(source_id="registers", reference="TC121-confirmed",
                                          initiation="TC121-requested", actor="SUP-01")]
    cost, = [s for s in second["steps"] if s["item_id"] == second["next_step_id"]]
    assert cost["status"] == "open" and cost["expected_source_ids"] == ["claim-updates"]
    assert "claim:C121" not in cases[2]
    closed, = [c for c in history[2]["case_changes"] if c["case_id"] == "claim:C121"]
    disposition, = [s for s in closed["step_results"] if s["status"] == "completed"]
    assert (disposition["evidence"][0]["reference"], disposition["evidence"][0]["actor"],
            disposition["evidence"][0]["cost_id"]) == ("page-6", "FIN-01", "COST-121")
    assert {s["required_role"] for s in closed["step_results"] if s["status"] == "superseded"} == {
        "administration", "budget_owner", "supervisor"}
    assert closed["current_claim"]["status"] == "ready" and len(closed["current_claim"]["decision_ids"]) == 3
    assert cases[0]["cancellation:TC122"]["subject_id"] == "TC122"
    assert "cancellation:TC122" not in cases[1]
    assert cases[1]["claim:C17"]["open_step_count"] == 1
    assert cases[1]["claim:C17"]["next_owner"] == "FIN-01"
    c20 = cases[2]["claim:C20"]
    assert c20["next_owner"] == "FIN-01" and c20["open_step_count"] == 1
    refund, = [s for s in c20["steps"] if s["status"] == "completed"]
    assert (refund["evidence"][0]["reference"], refund["evidence"][0]["original_transfer"]) == ("F-C20-2", "F-C20-1")
    assert "claim:C20" not in cases[3]
    c18 = cases[3]["claim:C18"]
    late, = [s for s in c18["steps"] if s["item_id"] == "issue:finance-C18-late-transfer"]
    assert (c18["revision"], late["revision"], late["request_id"]) == (2, 1, "REQ-C18")
    assert all(s["status"] == "open" for s in cases[3]["claim:C116"]["steps"])


def test_finance_disposition_needs_bound_update_even_after_case_leaves_flat_queue(replay_root):
    from case_queue import advance_cases
    from receipts import load_receipts
    from workbook import load_registers
    run = replay_root / "artifacts/runs" / RUN_ID
    second = json.loads(deliver(run, write=False)[run / "repair-queue-batch-2.json"])
    case, = [c for c in second if c["case_id"] == "claim:C121"]
    third = json.loads((run / "batches/batch-3.json").read_bytes())
    sheets = load_registers(run / "retained/registers.xlsx")
    receipts = load_receipts(run / "retained/receipts.pdf")
    # Withhold the update binder from the evidence check, leaving the original snapshots intact.
    cases, _ = advance_cases(third, [], {case["case_id"]: case}, sheets, [], receipts, {})
    assert cases[case["case_id"]]["next_owner"] == "FIN-01"
    assert cases[case["case_id"]]["status"] == "open"


def test_cost_evidence_and_entitlement_remain_distinct_in_the_handoff(final_state):
    from claims_csv import render_claims

    rows = {r["claim_id"]: r for r in csv.DictReader(StringIO(render_claims(final_state)))}
    for cid, cents, claim_page, receipt_page, permit in (
            ("C10", 9000, 10, 5, "late_permit"), ("C25", 10000, 24, 14, "permit_unapproved")):
        record = claim(final_state, cid)
        line, = record["lines"]
        assert (line["claim_page"], line["receipt_page"], line["merchant_transaction_ids"]) == (
            claim_page, receipt_page, ["M-" + line["cost_id"]])
        assert line["fx_reference"] == "FX-EUR" and line["cap_reference"] is None
        assert (line["policy_amount_cents"], line["allowed_cents"], line["permit_finding"]) == (cents, None, permit)
        assert (record["allowed_cents"], record["authorized_cents"], record["status"]) == (None, None, "held")
        assert (rows[cid]["allowed_cents"], rows[cid]["paid_cents"], rows[cid]["balance_cents"]) == ("", "0", "")
    for cid, expected in (("C114", [2000, None]), ("C117", [None, 4000])):
        record = claim(final_state, cid)
        assert [line["allowed_cents"] for line in record["lines"]] == expected
        assert record["allowed_cents"] is None
    lodging, = claim(final_state, "C07")["lines"]
    assert (lodging["documented_amount"], lodging["policy_amount_cents"], lodging["cap_reference"]) == (
        "360.00", 30000, "CAP-lodging")
    assert rows["C15"]["allowed_cents"] == "0"
    line, = claim(final_state, "C12")["lines"]
    assert line["filing_findings"] and line["exception_evidence"]["resolved_findings"] == ["late_filing"]
    assert (line["exception_evidence"]["actor"], line["exception_evidence"]["page"]) == ("FIN-01", 5)


@pytest.mark.parametrize(("field", "value"), [
    ("authorizing_officer", "FIN-02"), ("claim_id", "C11"), ("revision", 1),
    ("cost_id", "COST-11"), ("covered_issues", "Late permit"), ("reason", ""),
])
def test_revised_filing_exception_requires_its_exact_scope(replay_root, monkeypatch, field, value):
    original = later_batches.read_updates

    def changed(path):
        updates = original(path)
        update = next(u for u in updates if u["claim_id"] == "C12")
        update["finance_exception"][field] = value
        return updates

    monkeypatch.setattr(later_batches, "read_updates", changed)
    _, state = later_batches.apply_batch(replay_root, RUN_ID, 3, write=False)
    record = claim(state, "C12")
    line, = record["lines"]
    assert record["revision"] == 2 and record["status"] == "held" and record["allowed_cents"] is None
    assert line["policy_amount_cents"] == 7000 and line["filing_findings"]
    assert "exception_evidence" not in line and not record.get("finance_exception")
    assert not any(r["claim_id"] == "C12" for r in state["requests"])


def test_disposition_for_another_cancellation_cannot_price_c121(replay_root, monkeypatch):
    original = later_batches.read_updates

    def changed(path):
        updates = original(path)
        update = next(u for u in updates if u["claim_id"] == "C121")
        update["finance_exception"]["cancellation_id"] = "TC122"
        return updates

    monkeypatch.setattr(later_batches, "read_updates", changed)
    _, state = later_batches.apply_batch(replay_root, RUN_ID, 3, write=False)
    line, = claim(state, "C121")["lines"]
    assert (line["policy_amount_cents"], line["allowed_cents"], line["owner"]) == (3000, None, "FIN-01")
    assert line["cancellation_findings"]["TC121"]["disposition_page"] is None
    assert not any(r["claim_id"] == "C121" for r in state["requests"])


@pytest.mark.parametrize("second_matches", [True, False])
def test_revised_cost_requires_one_qualifying_transaction(replay_root, monkeypatch, second_matches):
    original = later_batches.load_registers

    def changed(path):
        sheets = original(path)
        payments = sheets["Merchant payments"]
        native = next(r for r in payments if r["Expense reference"] == "COST-12")
        extra = dict(native, **{"Transaction reference": "M-OTHER"})
        if not second_matches:
            extra["Employee ID"] = "EMP-02"
        payments.insert(0, extra)
        return sheets

    monkeypatch.setattr(later_batches, "load_registers", changed)
    _, state = later_batches.apply_batch(replay_root, RUN_ID, 3, write=False)
    line, = claim(state, "C12")["lines"]
    assert line["merchant_transaction_ids"] == (["M-COST-12", "M-OTHER"] if second_matches else ["M-COST-12"])
    assert line["allowed_cents"] == (None if second_matches else 7000)
    assert any(r["claim_id"] == "C12" for r in state["requests"]) != second_matches
