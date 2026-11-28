"""End-to-end retained run, operational outputs and replay failure behavior."""

import csv
import hashlib
import io
import json
import shutil
from pathlib import Path

import pytest

from full_delivery import _seal, deliver
from verify_run import replay_run, verify_run


ROOT = Path(__file__).resolve().parents[1]
RUN_ID = "run-20261127-stage12-replay"
RUN = ROOT / "artifacts/runs" / RUN_ID


def test_full_source_and_snapshot_inventory_with_byte_identical_replay():
    counts = verify_run(ROOT, RUN_ID)
    assert counts == dict(snapshots=5, claims=121, costs=203, receipts=203,
                          finance_events=219, cancellation_events=8, issues=16)
    assert replay_run(ROOT, RUN_ID)
    final = json.loads((RUN / "batches/batch-4.json").read_text())
    issues = {x["record_id"] for x in final["issues"]}
    assert all(set(x["issue_record_ids"]) <= issues for x in final["travel_cancellations"])


def test_csv_report_and_queue_agree_with_final_snapshot():
    outputs = deliver(RUN, write=False)
    assert all(path.read_bytes() == data for path, data in outputs.items())
    final = json.loads((RUN / "batches/batch-4.json").read_text())
    rows = list(csv.DictReader(io.StringIO((RUN / "claims.csv").read_text(), newline="")))
    assert len(rows) == len(final["claims"]) == 121
    for row, claim in zip(rows, final["claims"]):
        for key in row:
            assert row[key] == ("" if claim[key] is None else str(claim[key]))
    report = (RUN / "report.md").read_text()
    assert "| Current authorized entitlement | 11,934.15 |" in report and "EUR 12,034.15" in report
    assert "Outstanding accepted requests: EUR 0.00" in report
    assert "permit P121" in report and "EUR -100.00" in report
    assert "Claimless cancellation processes: TC122" in report
    assert "Financially unresolved processes: TC018" in report
    for issue in final["issues"]:
        assert issue["record_id"] in report
    current_queue = json.loads((RUN / "repair-queue-batch-4.json").read_text())
    assert len(current_queue) == 27 and all(item["owner"] for item in current_queue)
    assert any(item["item_id"] == "issue:finance-C18-late-transfer" and item["owner"] == "FIN-01"
               for item in current_queue)


def test_queue_history_links_each_snapshot_and_tracks_deltas():
    history = json.loads((RUN / "repair-queue-history.json").read_text())
    assert len(history) == 4
    prior = set()
    for number, entry in enumerate(history, 1):
        queue = json.loads((RUN / f"repair-queue-batch-{number}.json").read_text())
        current = {item["item_id"] for item in queue}
        assert entry["run_id"] == RUN_ID and entry["batch_id"] == f"batch-{number}"
        assert entry["snapshot_sha256"] == hashlib.sha256(
            (RUN / "batches" / f"batch-{number}.json").read_bytes()).hexdigest()
        assert entry["open_item_count"] == len(queue)
        assert set(entry["new_item_ids"]) == current - prior
        assert set(entry["left_open_queue_item_ids"]) == prior - current
        assert set(entry["continued_item_ids"]) == current & prior
        prior = current
    assert [entry["open_item_count"] for entry in history] == [28, 39, 33, 27]


def test_retry_accepts_identical_outputs_and_rejects_changed_content(tmp_path):
    assert deliver(RUN, write=True) == deliver(RUN, write=False)
    target = tmp_path / "sealed.json"
    _seal(target, b"first")
    _seal(target, b"first")
    with pytest.raises(ValueError, match="linked new run"):
        _seal(target, b"changed")
    assert target.read_bytes() == b"first"


def test_missing_corrupt_prior_and_changed_input_are_reported(tmp_path):
    scratch = tmp_path / "artifacts/runs" / RUN_ID
    shutil.copytree(RUN, scratch)
    shutil.copy2(ROOT / "snapshot.schema.json", tmp_path / "snapshot.schema.json")
    prior = scratch / "batches/batch-3.json"
    original = prior.read_bytes()
    prior.unlink()
    with pytest.raises(ValueError, match="Missing prior"):
        verify_run(tmp_path, RUN_ID)
    prior.write_bytes(original + b" ")
    with pytest.raises(ValueError, match="Predecessor hash mismatch"):
        verify_run(tmp_path, RUN_ID)
    prior.write_bytes(original)
    workbook = scratch / "retained/registers.xlsx"
    workbook.write_bytes(workbook.read_bytes() + b"changed")
    with pytest.raises(ValueError, match="Source hash mismatch: registers"):
        verify_run(tmp_path, RUN_ID)


def test_corrected_run_links_superseded_sealed_result():
    link = json.loads((RUN / "replay.json").read_text())
    previous = ROOT / "artifacts/runs" / link["source_run"]
    assert link["mode"] == "offline-replay"
    assert link["superseded_sha256"] == hashlib.sha256(
        (previous / link["source_snapshot"]).read_bytes()).hexdigest()
    old_manifest = json.loads((previous / "sources.json").read_text())
    new_manifest = json.loads((RUN / "sources.json").read_text())
    assert [(x["source_id"], x["sha256"], x["observed_at"]) for x in old_manifest["files"]] == [
        (x["source_id"], x["sha256"], x["observed_at"]) for x in new_manifest["files"]]
    assert (previous / "batches/batch-4.json").read_bytes() != (RUN / "batches/batch-4.json").read_bytes()

def test_provenance_revision_preserves_all_batch_results():
    link = json.loads((RUN / "replay.json").read_text())
    previous = RUN.parent / link["source_run"]
    assert (RUN / link["errata"]).read_bytes() == (ROOT / "artifacts/replay-errata.json").read_bytes()
    for path in sorted((previous / "batches").glob("*.json")):
        before = json.loads(path.read_bytes())
        after = json.loads((RUN / "batches" / path.name).read_bytes())
        for field in ("run_id", "source_binding", "predecessor"):
            del before[field], after[field]
        assert before == after, path.name
    assert (RUN / "claims.csv").read_bytes() == (previous / "claims.csv").read_bytes()
    for batch in range(1, 5):
        name = f"repair-queue-batch-{batch}.json"
        expected = json.loads((previous / name).read_bytes())
        for item in expected:
            assert item["run_id"] == previous.name
            item["run_id"] = RUN.name
        assert json.loads((RUN / name).read_bytes()) == expected, name
    manifest = json.loads((RUN / "sources.json").read_text())
    registers, = [item for item in manifest["files"] if item["source_id"] == "registers"]
    assert (registers["business_version"], registers["version"]) == ("SRC-D-3", None)
    report = (RUN / "report.md").read_text()
    assert "SRC-D-3" in report and link["errata"] in report


def test_confirmation_closes_only_the_supervisor_item():
    history = json.loads((RUN / "repair-queue-history.json").read_text())
    second = history[1]
    tc121 = next(r for r in second["verified_responses"] if r["cancellation_id"] == "TC121")
    assert tc121["event_id"] == "TC121-confirmed" and tc121["financial_status"] == "unresolved"
    assert tc121["item_id"] in second["left_open_queue_item_ids"]
    continued = "cancellation:TC121:cancellation-TC121-costs"
    assert continued in second["continued_item_ids"]
    changed = next(item for item in second["changed_items"] if item["item_id"] == continued)
    assert "TC121-confirmed" in changed["fields"]["cancellation_event_ids"]["after"]


def test_fresh_capture_report_uses_capture_provenance(tmp_path):
    # Exercise rendering with a fresh capture envelope using local fixture bytes.
    scratch = tmp_path / RUN.name
    shutil.copytree(RUN, scratch)
    (scratch / "replay.json").unlink()
    (scratch / "capture-gaps.json").write_text("[]")
    report = deliver(scratch, write=False)[scratch / "report.md"].decode()
    assert "Fresh source capture." in report
    assert "replay.json" not in report


def test_owners_and_return_reasons_survive_all_batches():
    for number in range(1, 5):
        queue = json.loads((RUN / f"repair-queue-batch-{number}.json").read_text())
        returned, = [q for q in queue if q["subject_id"] == "C21"]
        assert (returned["owner"], returned["next_action"]) == ("LEAD-01", "Obtain funding decision.")
        assert returned["decision_id"] == "D-C21-1-claim-budget_owner-1"
        director, = [q for q in queue if q["subject_id"] == "C119"]
        assert (director["owner"], director["required_role"]) == ("DIR-01", "director")
        category, = [q for q in queue if q["subject_id"] == "C117"]
        assert (category["owner"], category["expected_source_ids"]) == ("FIN-01", ["claim-updates"])
