from datetime import timedelta

import batch2
from batch1 import batch_one
from first_batch import first_batch
import later_batches
from test_event_transitions import modern_run


def test_retry_with_unexpected_amount_is_not_admitted(tmp_path, monkeypatch):
    run_id = "run-test-finance-payload"
    modern_run(tmp_path, run_id)
    first_batch(tmp_path, run_id)
    batch_one(tmp_path, run_id)
    batch2.batch_two(tmp_path, run_id)

    load = later_batches.load_registers

    def malformed_retry(path):
        sheets = load(path)
        event = next(row for row in sheets["Finance activity"]
                     if row["Activity reference"] == "F-C17-2")
        event["Amount (EUR)"] = 1.0
        return sheets

    monkeypatch.setattr(later_batches, "load_registers", malformed_retry)
    _, result = later_batches.apply_batch(tmp_path, run_id, 3, write=False)

    assert "F-C17-2" not in result["admitted_event_ids"]
    assert next(row for row in result["claims"] if row["claim_id"] == "C17")["paid_cents"] == 0
    issue = next(row for row in result["issues"] if row["record_id"] == "F-C17-2")
    assert issue["owner"] == "Finance"


def test_acceptance_and_settlement_arriving_together_follow_event_time(tmp_path, monkeypatch):
    run_id = "run-test-finance-same-batch"
    modern_run(tmp_path, run_id)
    first_batch(tmp_path, run_id)
    batch_one(tmp_path, run_id)
    batch2.batch_two(tmp_path, run_id)

    load = later_batches.load_registers

    def move_settlement(path):
        sheets = load(path)
        accepted = next(row for row in sheets["Finance activity"]
                        if row["Activity reference"] == "F-C09-accepted")
        settlement = next(row for row in sheets["Finance activity"]
                          if row["Activity reference"] == "F-C09-1")
        settlement["Arrival batch"] = 3
        settlement["Activity time (UTC)"] = accepted["Activity time (UTC)"] + timedelta(hours=1)
        return sheets

    monkeypatch.setattr(later_batches, "load_registers", move_settlement)
    _, result = later_batches.apply_batch(tmp_path, run_id, 3, write=False)

    assert {"F-C09-accepted", "F-C09-1"} <= set(result["admitted_event_ids"])
    assert next(row for row in result["claims"] if row["claim_id"] == "C09")["paid_cents"] == 8000


def test_duplicate_settlement_is_inert_and_conflict_keeps_first_admitted_money(tmp_path, monkeypatch):
    for conflict in (False, True):
        case_root = tmp_path / str(conflict)
        case_root.mkdir()
        run_id = f"run-test-finance-replay-{conflict}"
        modern_run(case_root, run_id)
        first_batch(case_root, run_id)
        batch_one(case_root, run_id)
        batch2.batch_two(case_root, run_id)
        later_batches.apply_batch(case_root, run_id, 3)

        load = later_batches.load_registers

        def replay_settlement(path):
            sheets = load(path)
            event = next(row for row in sheets["Finance activity"]
                         if row["Activity reference"] == "F-C01-1" and row["Arrival batch"] == 4)
            if conflict:
                event["Amount (EUR)"] = 999.99
            return sheets

        monkeypatch.setattr(later_batches, "load_registers", replay_settlement)
        _, result = later_batches.apply_batch(case_root, run_id, 4, write=False)
        c01 = next(row for row in result["claims"] if row["claim_id"] == "C01")
        assert c01["paid_cents"] == 10000
        conflict_issue = any(row["record_id"] == "F-C01-1" for row in result["issues"])
        assert conflict_issue is conflict
        monkeypatch.setattr(later_batches, "load_registers", load)
