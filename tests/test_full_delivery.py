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
RUN_ID = "run-20261127-stage6-final-replay"
RUN = ROOT / "artifacts/runs" / RUN_ID


def test_full_source_and_snapshot_inventory_with_byte_identical_replay():
    counts = verify_run(ROOT, RUN_ID)
    assert counts == dict(snapshots=5, claims=121, costs=203, receipts=203,
                          finance_events=219, cancellation_events=8, issues=22)
    assert replay_run(ROOT, "run-20261127-stage10-replay")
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
    assert "EUR 13,354.16" in report and "EUR 12,034.15" in report
    assert "EUR 1,370.01" in report
    assert "Claimless cancellation processes: TC122" in report
    assert "Financially unresolved processes: TC018" in report
    for issue in final["issues"]:
        assert issue["record_id"] in report and issue["owner"] in report
    current_queue = json.loads((RUN / "repair-queue-batch-4.json").read_text())
    assert len(current_queue) == 23 and all(item["owner"] for item in current_queue)
    assert any(item["item_id"] == "issue:finance-C18-late-transfer" and item["owner"] == "Finance"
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
    assert [entry["open_item_count"] for entry in history] == [22, 31, 26, 23]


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
