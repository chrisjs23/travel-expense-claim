"""Create a labelled delivery from the retained files of a completed run."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess

from batch1 import batch_one
from batch2 import batch_two
from capture import workbook_business_version
from snapshot_chain import business_layout
from first_batch import first_batch
from fx_delivery import merge_rate, parse_delivery
from workbook import load_registers
from full_delivery import deliver
from later_batches import apply_batch
from verify_ancestry import verify_ancestry
from verify_capture import verify as verify_capture
from verify_run import verify_run


def implementation_revision():
    """Identify the committed source that is actually executing the replay."""
    root = Path(__file__).resolve().parents[2]
    paths = ["skills/travel-expense-claim", "requirements-stage2.txt", "snapshot.schema.json"]
    changed = subprocess.check_output(["git", "status", "--porcelain", "--untracked-files=all", "--", *paths],
                                      cwd=root, text=True)
    if changed:
        raise ValueError("Commit the implementation, schema and dependencies before recording a delivery revision")
    return subprocess.check_output(["git", "rev-parse", "--verify", "HEAD"], cwd=root, text=True).strip()


def build(root, source_id, run_id, reason, errata=None, fx_delivery=None, record_implementation=False):
    for name in (source_id, run_id):
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", name):
            raise ValueError("Expected a single run ID")
    if not reason.strip():
        raise ValueError("A replay reason is required")
    runs = root / "artifacts/runs"
    source, run = runs / source_id, runs / run_id
    if source.is_symlink():
        raise ValueError("The source run must be a retained run directory")
    manifest = json.loads((source / "sources.json").read_bytes())
    retained_paths = []
    for item in manifest["files"]:
        relative = Path(item.get("path") or "")
        if len(relative.parts) != 2 or relative.parts[0] != "retained" or relative.name == "..":
            raise ValueError("Expected a file in the retained directory")
        retained_paths.append(relative)
    if len(set(retained_paths)) != len(retained_paths):
        raise ValueError("Duplicate retained source paths")
    if verify_capture(source) < 5:
        raise ValueError("A completed source capture is required")
    counts = verify_run(root, source_id)
    last = counts["snapshots"] if business_layout(manifest) else counts["snapshots"] - 1
    target = f"batches/batch-{last}.json"
    link = dict(mode="offline-replay", source_run=source_id, source_snapshot=target,
                superseded_sha256=hashlib.sha256((source / target).read_bytes()).hexdigest(),
                reason=reason)
    if record_implementation:
        link["implementation_revision"] = implementation_revision()
    manifest["run_id"] = run_id
    registers = next(item for item in manifest["files"] if item["source_id"] == "registers")
    revision = workbook_business_version(source / registers["path"])
    if revision is None:
        raise ValueError("The registers have no consistent workbook revision")
    if "http_last_modified" not in registers:
        # The earlier capture selected ETag or Last-Modified into one field.
        # Its value is null in the supplied workbook capture.
        previous = registers["version"]
        registers["http_last_modified"] = registers["http_etag"] = None
        if previous is not None:
            registers["legacy_http_revision"] = previous
    registers["version"] = registers["business_version"] = revision
    replies = {n: (source / "replies" / f"batch-{n}.json").read_bytes() for n in range(5, last + 1)
               if (source / "replies" / f"batch-{n}.json").exists()}
    if fx_delivery is not None:
        payload = Path(fx_delivery).read_bytes()
        delivery = json.loads(payload)
        arrival = delivery.get("arrival_batch") if isinstance(delivery, dict) else None
        if type(arrival) is not int or not 5 <= arrival <= last + 1:
            raise ValueError("FX delivery needs the next batch number or an exact redelivery")
        if arrival in replies and replies[arrival] != payload:
            raise ValueError("Conflicting redelivery for a sealed FX batch")
        replies[arrival] = payload
    # Check the entire evidence sequence before reserving a new run directory.
    if replies:
        sheets = load_registers(source / registers["path"])
        for n, data in replies.items():
            _, rate = parse_delivery(data, n, manifest)
            merge_rate(sheets, rate)
    run.mkdir()
    (run / "retained").mkdir()
    for relative in retained_paths:
        shutil.copyfile(source / relative, run / relative)
    if replies:
        (run / "replies").mkdir()
        for number, data in replies.items():
            (run / "replies" / f"batch-{number}.json").write_bytes(data)
    if errata:
        shutil.copyfile(errata, run / "replay-errata.json")
        link["errata"] = "replay-errata.json"
    for name, data in (("sources.json", manifest), ("replay.json", link)):
        (run / name).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    first_batch(root, run_id)
    batch_one(root, run_id)
    batch_two(root, run_id)
    for number in range(3, max(last, max(replies, default=4)) + 1):
        apply_batch(root, run_id, number)
    verify_run(root, run_id)
    verify_ancestry(run)
    deliver(run)
    return run


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source_id")
    parser.add_argument("run_id")
    parser.add_argument("--reason", required=True)
    parser.add_argument("--errata", type=Path)
    parser.add_argument("--record-implementation", action="store_true",
                        help="Bind this delivery to the clean implementation checkout's Git revision")
    parser.add_argument("--fx-delivery", type=Path, help="Consume one labelled Finance FX extract in the next batch")
    args = parser.parse_args()
    print(build(Path.cwd(), args.source_id, args.run_id, args.reason, args.errata, args.fx_delivery,
                args.record_implementation))
