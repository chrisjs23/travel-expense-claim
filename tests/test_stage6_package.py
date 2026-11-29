"""Independent cutoff, retry, and recovery checks for the corrected handoff."""

import hashlib
import json
import shutil
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

import pytest

import full_delivery
from offline_replay import build
from verify_run import verify_run
from workbook import load_registers


ROOT = Path(__file__).resolve().parents[1]
RUN_ID = "run-20261129-corrected-handoff"
RUN = ROOT / "artifacts/runs" / RUN_ID


def _snapshot(run, batch):
    return json.loads((run / f"batches/batch-{batch}.json").read_bytes())


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _copy_run_context(root, source):
    """Copy the run and its retained replay ancestry into an isolated test root."""
    shutil.copy2(ROOT / "snapshot.schema.json", root / "snapshot.schema.json")
    runs = root / "artifacts/runs"
    runs.mkdir(parents=True, exist_ok=True)
    current = source
    while current.name not in {p.name for p in runs.iterdir()}:
        destination = runs / current.name
        shutil.copytree(current, destination)
        replay = current / "replay.json"
        if not replay.exists():
            break
        source_id = json.loads(replay.read_bytes())["source_run"]
        current = ROOT / "artifacts/runs" / source_id
    return runs / source.name


def test_cash_reconciles_independently_at_all_four_arrival_cutoffs():
    sheets = load_registers(RUN / "retained/registers.xlsx")
    finance = sheets["Finance activity"]
    cancellations = sheets["Travel cancellations"]
    assert len({r["Activity reference"] for r in finance}) == 219
    assert len({r["Cancellation activity reference"] for r in cancellations}) == 8
    assert [len({r["Activity reference"] for r in finance if r["Arrival batch"] <= n})
            for n in range(1, 5)] == [100, 200, 210, 219]
    assert [len({r["Cancellation reference"] for r in cancellations if r["Arrival batch"] <= n})
            for n in range(1, 5)] == [2, 3, 4, 4]
    assert [len({r["Cancellation activity reference"] for r in cancellations if r["Arrival batch"] <= n})
            for n in range(1, 5)] == [2, 6, 8, 8]

    for batch, expected_eur in enumerate(("0.00", "11539.15", "11634.15", "12034.15"), 1):
        seen = {}
        for row in sorted(finance, key=lambda r: (r["Arrival batch"], r["Activity time (UTC)"])):
            if row["Arrival batch"] <= batch:
                seen.setdefault(row["Activity reference"], row)
        transfers = {}
        by_claim = defaultdict(int)
        for ref, row in seen.items():
            kind = row["Activity type"]
            if kind not in ("settled", "refund"):
                continue
            amount = int(Decimal(str(row["Amount (EUR)"])) * 100)
            if kind == "settled":
                transfers[ref] = (row["Request reference"], row["Claim reference"])
                by_claim[row["Claim reference"]] += amount
            else:
                original = row["Original activity reference"]
                assert original in transfers
                assert transfers[original] == (row["Request reference"], row["Claim reference"])
                assert seen[original]["Activity type"] == "settled"
                by_claim[row["Claim reference"]] -= amount

        snapshot = _snapshot(RUN, batch)
        assert set(snapshot["admitted_event_ids"]) == set(seen)
        native_cancellation_events = {r["Cancellation activity reference"] for r in cancellations
                                      if r["Arrival batch"] <= batch}
        snapshot_cancellation_events = {event_id for process in snapshot["travel_cancellations"]
                                        for event_id in process["admitted_cancellation_event_ids"]}
        assert snapshot_cancellation_events == native_cancellation_events
        assert {process["cancellation_id"] for process in snapshot["travel_cancellations"]} == {
            r["Cancellation reference"] for r in cancellations if r["Arrival batch"] <= batch}
        assert sum(by_claim.values()) == int(Decimal(expected_eur) * 100)
        assert {c["claim_id"]: c["paid_cents"] for c in snapshot["claims"]} == {
            c["claim_id"]: by_claim[c["claim_id"]] for c in snapshot["claims"]}
        assert set(by_claim).issubset({c["claim_id"] for c in snapshot["claims"]})
        assert {c["claim_id"] for c in snapshot["claims"]} == {
            f"C{n:02d}" for n in range(1, 122) if batch >= 3 or n != 24}
        terminal_counts = {
            1: {"ready": 100, "held": 16, "withdrawn": 1, "rejected": 1, "closed-no-payment": 2},
            2: {"closed-reimbursed": 95, "held": 19, "withdrawn": 1, "rejected": 1,
                "closed-no-payment": 2, "pending": 2},
            3: {"closed-reimbursed": 96, "held": 16, "ready": 5, "withdrawn": 1,
                "rejected": 1, "closed-no-payment": 2},
            4: {"closed-reimbursed": 103, "held": 14, "withdrawn": 1, "rejected": 1,
                "closed-no-payment": 2},
        }
        assert dict(Counter(c["status"] for c in snapshot["claims"])) == terminal_counts[batch]


def test_interrupted_render_is_atomic_and_retry_is_byte_identical(tmp_path, monkeypatch):
    run = _copy_run_context(tmp_path, RUN)
    sealed_before = {p.relative_to(run): _sha(p) for p in (run / "batches").glob("batch-*.json")}
    output_names = ("claims.csv", "report.md", *(f"repair-queue-batch-{n}.json" for n in range(1, 5)),
                    "repair-queue-history.json")
    for name in output_names:
        (run / name).unlink(missing_ok=True)

    real_temp = full_delivery.NamedTemporaryFile

    class PartialFile:
        def __init__(self, *args, **kwargs):
            self.file = real_temp(*args, **kwargs)

        def __enter__(self):
            self.file.__enter__()
            return self

        def __exit__(self, *args):
            return self.file.__exit__(*args)

        @property
        def name(self):
            return self.file.name

        def write(self, data):
            self.file.write(data[: max(1, len(data) // 2)])
            self.file.flush()
            raise RuntimeError("simulated interruption during output write")

        def __getattr__(self, name):
            return getattr(self.file, name)

    monkeypatch.setattr(full_delivery, "NamedTemporaryFile", PartialFile)
    with pytest.raises(RuntimeError, match="simulated interruption"):
        full_delivery.deliver(run, write=True)
    assert all(not (run / name).exists() for name in output_names)
    assert not any(p.name.startswith(f".{name}.") for p in run.iterdir() for name in output_names)
    assert {p.relative_to(run): _sha(p) for p in (run / "batches").glob("batch-*.json")} == sealed_before

    monkeypatch.setattr(full_delivery, "NamedTemporaryFile", real_temp)
    outputs = full_delivery.deliver(run, write=True)
    first = {path.name: path.read_bytes() for path in outputs}
    assert full_delivery.deliver(run, write=True) == outputs
    assert {path.name: path.read_bytes() for path in outputs} == first


def test_damaged_predecessor_is_rejected_before_delivery_writes(tmp_path):
    run = _copy_run_context(tmp_path, RUN)
    (run / "report.md").unlink(missing_ok=True)
    predecessor = run / "batches/batch-2.json"
    predecessor.write_bytes(predecessor.read_bytes() + b" ")
    before = {p.relative_to(run): _sha(p) for p in run.rglob("*") if p.is_file()}
    with pytest.raises(ValueError):
        full_delivery.deliver(run, write=True)
    after = {p.relative_to(run): _sha(p) for p in run.rglob("*") if p.is_file()}
    assert before == after
    assert not (run / "report.md").exists()


def test_recovery_replays_intact_history_into_new_run_and_preserves_source_seals(tmp_path):
    root = tmp_path
    damaged = _copy_run_context(root, RUN)
    source_parent = root / "artifacts/runs"
    predecessor = damaged / "batches/batch-2.json"
    predecessor.write_bytes(predecessor.read_bytes() + b" ")
    damaged_hashes = {p.relative_to(damaged): _sha(p) for p in damaged.rglob("*") if p.is_file()}
    with pytest.raises(ValueError):
        verify_run(root, damaged.name)
    source_id = json.loads((damaged / "replay.json").read_bytes())["source_run"]
    source = source_parent / source_id
    original_hashes = {p.relative_to(source): _sha(p) for p in source.rglob("*") if p.is_file()}
    new_id = "run-20261129-corrected-handoff-recovered"
    built = build(root, source_id, new_id, f"recover {damaged.name} after batch 2 hash mismatch")
    assert built == source_parent / new_id
    assert verify_run(root, new_id)["snapshots"] == 4
    assert {p.relative_to(source): _sha(p) for p in source.rglob("*") if p.is_file()} == original_hashes
    assert {p.relative_to(damaged): _sha(p) for p in damaged.rglob("*") if p.is_file()} == damaged_hashes
    original_manifest = json.loads((source / "sources.json").read_bytes())
    recovered_manifest = json.loads((built / "sources.json").read_bytes())
    assert {row["source_id"]: row["observed_at"] for row in original_manifest["files"]} == {
        row["source_id"]: row["observed_at"] for row in recovered_manifest["files"]}
    for batch in range(1, 5):
        old, new = _snapshot(source, batch), _snapshot(built, batch)
        assert new["batch_id"] == old["batch_id"]
        assert new["admitted_event_ids"] == old["admitted_event_ids"]
        assert new["claims"] == old["claims"]
        assert new["travel_cancellations"] == old["travel_cancellations"]
    assert {p.name: _sha(p) for p in (source / "retained").iterdir() if p.is_file()} == {
        p.name: _sha(p) for p in (built / "retained").iterdir() if p.is_file()}
