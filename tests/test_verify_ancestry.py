import hashlib
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "skills/travel-expense-claim"))
from verify_ancestry import verify_ancestry

ROOT = Path(__file__).parents[1]


def test_historical_stage11_requires_linked_erratum():
    with pytest.raises(ValueError, match="Replay source snapshot mismatch"):
        verify_ancestry(ROOT / "artifacts/runs/run-20261127-stage11-replay")


def _write_run(root, name, source_name=None, replay=None):
    run = root / "artifacts/runs" / name
    (run / "retained").mkdir(parents=True)
    (run / "batches").mkdir()
    files = []
    for sid in sorted({"policy", "initial-claims", "claim-updates", "receipts", "registers"}):
        path = run / "retained" / sid
        path.write_text(sid)
        files.append({"source_id": sid, "path": f"retained/{sid}",
                      "sha256": hashlib.sha256(sid.encode()).hexdigest(), "status": "read",
                      "error": None, "url": f"https://example.test/{sid}", "locator": "content",
                      "observed_at": "2026-01-01T00:00:00Z", "version": "1"})
    (run / "sources.json").write_text(json.dumps({"run_id": name, "source_version": "v1",
        "case_clock": {"date": "2026-01-01", "timezone": "UTC"}, "files": files}))
    source_hash = hashlib.sha256((run / "sources.json").read_bytes()).hexdigest()
    previous = None
    for batch_id in ("batch-1-intake", "batch-1", "batch-2"):
        snapshot = {"run_id": name, "batch_id": batch_id,
                    "predecessor": previous,
                    "source_binding": {"path": "../sources.json", "sha256": source_hash}}
        snapshot_path = run / "batches" / f"{batch_id}.json"
        snapshot_path.write_text(json.dumps(snapshot))
        previous = {"path": snapshot_path.name,
                    "sha256": hashlib.sha256(snapshot_path.read_bytes()).hexdigest()}
    if replay:
        (run / "replay.json").write_text(json.dumps(replay))
    else:
        (run / "capture-gaps.json").write_text("[]")
    return run


def test_linked_erratum_verifies_exact_replay_correction(tmp_path):
    source = _write_run(tmp_path, "source")
    corrected = source / "batches/batch-2.json"
    digest = hashlib.sha256(corrected.read_bytes()).hexdigest()
    run = _write_run(tmp_path, "replay", replay={"mode": "offline-replay", "source_run": "source",
        "source_snapshot": "batches/batch-1.json", "superseded_sha256": digest,
        "errata": "replay-errata.json"})
    replay_bytes = (run / "replay.json").read_bytes()
    (run / "replay-errata.json").write_text(json.dumps({"run_id": "replay", "errata": [{
        "run_id": "replay", "replay_sha256": hashlib.sha256(replay_bytes).hexdigest(),
        "original_path": "batches/batch-1.json", "original_sha256": digest,
        "source_run": "source", "corrected_path": "batches/batch-2.json", "reason": "Corrected source path."}]}))
    assert verify_ancestry(run) == ["replay", "source"]


def test_changed_source_manifest_field_is_rejected(tmp_path):
    source = _write_run(tmp_path, "source")
    run = _write_run(tmp_path, "replay", replay={"mode": "offline-replay", "source_run": "source",
        "source_snapshot": "batches/batch-2.json",
        "superseded_sha256": hashlib.sha256((source / "batches/batch-2.json").read_bytes()).hexdigest()})
    manifest = json.loads((run / "sources.json").read_text())
    manifest["files"][0]["version"] = "changed"
    (run / "sources.json").write_text(json.dumps(manifest))
    previous = None
    for batch_id in ("batch-1-intake", "batch-1", "batch-2"):
        path = run / "batches" / f"{batch_id}.json"
        snapshot = json.loads(path.read_text())
        snapshot["source_binding"]["sha256"] = hashlib.sha256((run / "sources.json").read_bytes()).hexdigest()
        snapshot["predecessor"] = previous
        path.write_text(json.dumps(snapshot))
        previous = {"path": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
    with pytest.raises(ValueError, match="Source manifest field version changed"):
        verify_ancestry(run)


def test_missing_replay_source_is_rejected(tmp_path):
    run = _write_run(tmp_path, "r", replay={"mode": "offline-replay", "source_run": "missing",
        "source_snapshot": "x", "superseded_sha256": "a"})
    with pytest.raises(ValueError, match="Missing replay source run"):
        verify_ancestry(run)


def test_manifest_hash_is_verified(tmp_path):
    run = _write_run(tmp_path, "r")
    (run / "retained/policy").write_text("wrong")
    with pytest.raises(ValueError, match="Retained source hash mismatch"):
        verify_ancestry(run)


def test_replay_cycle_is_rejected(tmp_path):
    run = _write_run(tmp_path, "loop")
    snapshot = run / "batches/batch-2.json"
    (run / "replay.json").write_text(json.dumps({"mode": "offline-replay", "source_run": "loop",
        "source_snapshot": "batches/batch-2.json", "superseded_sha256": hashlib.sha256(snapshot.read_bytes()).hexdigest()}))
    with pytest.raises(ValueError, match="Replay ancestry cycle"):
        verify_ancestry(run)


def test_path_traversal_is_rejected(tmp_path):
    run = _write_run(tmp_path, "escape")
    replay = {"mode": "offline-replay", "source_run": "../outside", "source_snapshot": "x",
              "superseded_sha256": "abc"}
    (run / "replay.json").write_text(json.dumps(replay))
    with pytest.raises(ValueError, match="Unsafe replay source run path"):
        verify_ancestry(run)

def test_missing_fresh_envelope_is_rejected(tmp_path):
    run = _write_run(tmp_path, "truncated")
    (run / "capture-gaps.json").unlink()
    with pytest.raises(ValueError, match="Missing fresh capture envelope"):
        verify_ancestry(run)
