"""Create a labelled delivery from the retained files of a completed run."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil

from batch1 import batch_one
from batch2 import batch_two
from capture import workbook_business_version
from first_batch import first_batch
from full_delivery import deliver
from later_batches import apply_batch
from verify_ancestry import verify_ancestry
from verify_capture import verify as verify_capture
from verify_run import verify_run


def build(root, source_id, run_id, reason, errata=None):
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
    if verify_capture(source) != 5:
        raise ValueError("A completed source capture is required")
    verify_run(root, source_id)
    target = "batches/batch-4.json"
    link = dict(mode="offline-replay", source_run=source_id, source_snapshot=target,
                superseded_sha256=hashlib.sha256((source / target).read_bytes()).hexdigest(),
                reason=reason)
    manifest["run_id"] = run_id
    registers = next(item for item in manifest["files"] if item["source_id"] == "registers")
    revision = workbook_business_version(source / registers["path"])
    if revision is None:
        raise ValueError("The registers have no consistent workbook revision")
    registers["business_version"] = revision
    run.mkdir()
    (run / "retained").mkdir()
    for relative in retained_paths:
        shutil.copyfile(source / relative, run / relative)
    if errata:
        shutil.copyfile(errata, run / "replay-errata.json")
        link["errata"] = "replay-errata.json"
    for name, data in (("sources.json", manifest), ("replay.json", link)):
        (run / name).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    first_batch(root, run_id)
    batch_one(root, run_id)
    batch_two(root, run_id)
    for number in (3, 4):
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
    args = parser.parse_args()
    print(build(Path.cwd(), args.source_id, args.run_id, args.reason, args.errata))
