"""Verify source, snapshot, and offline replay ancestry for a run directory."""
import argparse
import hashlib
import json
import re
from pathlib import Path

from capture import workbook_business_version
from source_inventory import source_index
from snapshot_chain import business_layout, check_prefix
from fx_delivery import read_bound_rate

SOURCE_IDS = {"policy", "initial-claims", "claim-updates", "receipts", "registers"}
BATCH_NAME = re.compile(r"batch-(\d+)(-intake)?\.json$")


def _hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _inside(base, relative, label):
    rel = Path(relative)
    _require(not rel.is_absolute() and ".." not in rel.parts, f"Unsafe {label} path: {relative}")
    result = base / rel
    _require(not any(p.is_symlink() for p in (result, *result.parents) if p != base.parent),
             f"Symlink in {label} path: {relative}")
    resolved_base = base.resolve()
    resolved = result.resolve()
    _require(resolved == resolved_base or resolved_base in resolved.parents,
             f"{label} path escapes run: {relative}")
    return result


def _snapshots(run):
    directory = run / "batches"
    _require(directory.is_dir() and not directory.is_symlink(), f"Missing batches directory: {run.name}")
    files = list(directory.glob("batch-*.json"))
    _require(files, f"No snapshots found: {run.name}")
    manifest = _json(run / "sources.json")
    modern = business_layout(manifest)
    ordered = [] if modern else [directory / "batch-1-intake.json"]
    ordered.extend(directory / f"batch-{i}.json" for i in range(1, len(files) + int(modern)))
    if modern:
        check_prefix(run, manifest, len(files))
    _require(set(ordered) == set(files), f"Missing or unexpected snapshot batch: {run.name}")
    _require(all(not path.is_symlink() for path in files), f"Symlink snapshot: {run.name}")
    for i, path in enumerate(ordered):
        snapshot = _json(path)
        if i + int(modern) > 4 and ("fx_delivery" in snapshot or (run / "replies" / path.name).exists()):
            read_bound_rate(run, snapshot, _json(run / "sources.json"))
        _require(snapshot.get("run_id") == run.name, f"Snapshot run ID mismatch: {path}")
        _require(snapshot.get("batch_id") == path.stem, f"Snapshot batch ID mismatch: {path}")
        binding = snapshot.get("source_binding") or {}
        _require(binding.get("path") == "../sources.json", f"Invalid source binding path: {path}")
        bound_source = path.parent / "../sources.json"
        _require(not bound_source.is_symlink() and bound_source.resolve() == (run / "sources.json").resolve()
                 and _hash(bound_source) == binding.get("sha256"),
                 f"Source binding mismatch: {path}")
        predecessor = snapshot.get("predecessor")
        if i == 0:
            _require(predecessor is None, f"Intake predecessor must be null: {path}")
        else:
            prior = ordered[i - 1]
            _require(isinstance(predecessor, dict), f"Missing predecessor: {path}")
            pred_path = _inside(path.parent, predecessor.get("path", ""), "predecessor")
            _require(pred_path == prior and _hash(pred_path) == predecessor.get("sha256"),
                     f"Predecessor mismatch: {path}")


def _validate_manifest(run):
    path = _inside(run, "sources.json", "manifest")
    manifest = _json(path)
    _require(manifest.get("run_id") == run.name, f"Manifest run ID mismatch: {run.name}")
    _require(isinstance(manifest.get("source_version"), str) and manifest["source_version"],
             f"Missing source_version: {run.name}")
    clock = manifest.get("case_clock")
    _require(isinstance(clock, dict) and isinstance(clock.get("date"), str)
             and isinstance(clock.get("timezone"), str), f"Invalid case_clock: {run.name}")
    items = manifest.get("files")
    source_index(manifest)
    for item in items:
        sid = item["source_id"]
        _require(item.get("status") in {"read", "unavailable"}, f"Invalid source status: {run.name}/{sid}")
        _require(isinstance(item.get("url"), str) and item["url"], f"Missing source URL: {run.name}/{sid}")
        _require(isinstance(item.get("locator"), str) and item["locator"], f"Missing source locator: {run.name}/{sid}")
        _require(isinstance(item.get("observed_at"), str) and item["observed_at"].endswith("Z"),
                 f"Invalid observed_at: {run.name}/{sid}")
        if item["status"] == "read":
            _require(item.get("path") and isinstance(item.get("sha256"), str),
                     f"Incomplete read binding: {run.name}/{sid}")
            retained = _inside(run, item["path"], "retained source")
            _require(retained.is_file() and _hash(retained) == item["sha256"],
                     f"Retained source hash mismatch: {run.name}/{sid}")
            if sid == "registers" and "business_version" in item:
                version = workbook_business_version(retained)
                _require(version and item["business_version"] == version
                         and ("http_last_modified" not in item or item["version"] == version), "Workbook business version mismatch")
            _require(item.get("error") is None, f"Read source has error: {run.name}/{sid}")
        else:
            _require(item.get("path") is None and item.get("sha256") is None and item.get("version") is None
                     and item.get("error"), f"Invalid unavailable source record: {run.name}/{sid}")
    return manifest, {x["source_id"]: x for x in items}


def verify_ancestry(run: Path) -> list[str]:
    run = Path(run)
    _require(not run.is_symlink(), "Run path cannot be a symlink")
    run = run.resolve()
    root = next((p for p in (run, *run.parents) if (p / "artifacts/runs").is_dir()), None)
    _require(root is not None, "Cannot locate artifacts/runs repository root")
    runs_root = root / "artifacts/runs"
    _require(run.parent == runs_root.resolve(), "Run must be directly inside artifacts/runs")

    errata = []
    visited, names, used_errata = set(), [], set()
    current = run
    baseline = None
    while current.name not in visited:
        name = current.name
        visited.add(name)
        names.append(name)
        manifest, sources = _validate_manifest(current)
        signature = {k: v for k, v in manifest.items() if k not in {"run_id", "files"}}
        if baseline is None:
            baseline = (signature, sources)
        else:
            _require(signature == baseline[0], f"Manifest envelope changed across replay: {name}")
            _require(set(sources) == set(baseline[1]), f"Source inventory changed across replay: {name}")
            for sid, item in sources.items():
                previous = baseline[1][sid]
                if sid == "registers" and "http_last_modified" in previous and "http_last_modified" not in item:
                    previous = dict(previous)
                    previous["version"] = (previous.pop("legacy_http_revision", None) or previous.get("http_etag")
                                           or previous.get("http_last_modified"))
                    previous.pop("http_etag", None)
                    previous.pop("http_last_modified")
                keys = set(item) | set(previous)
                if sid == "registers" and "business_version" not in item:
                    keys.discard("business_version")
                for key in keys:
                    _require(item.get(key) == previous.get(key),
                             f"Source manifest field {key} changed across replay: {name}/{sid}")
        _snapshots(current)

        replay_path = _inside(current, "replay.json", "replay record")
        if not replay_path.exists():
            gaps = _inside(current, "capture-gaps.json", "fresh capture envelope")
            _require(gaps.is_file() and isinstance(_json(gaps), list), f"Missing fresh capture envelope: {name}")
            break
        replay = _json(replay_path)
        _require(replay.get("mode") == "offline-replay", f"Replay is not labelled offline: {name}")
        if "errata" in replay:
            linked = _inside(current, replay["errata"], "replay errata")
            _require(linked.is_file(), f"Missing linked replay errata: {name}")
            entries = _json(linked).get("errata")
            _require(isinstance(entries, list) and entries, f"Empty errata inventory: {name}")
            errata.extend(entries)
        source_name = replay.get("source_run")
        _require(isinstance(source_name, str) and source_name, f"Missing replay source_run: {name}")
        source_run = _inside(runs_root, source_name, "replay source run")
        _require(source_run.parent == runs_root, f"Expected direct replay source run: {source_name}")
        _require(source_run.is_dir(), f"Missing replay source run: {source_name}")
        original_path, digest = replay.get("source_snapshot"), replay.get("superseded_sha256")
        _require(isinstance(original_path, str) and isinstance(digest, str),
                 f"Incomplete replay snapshot binding: {name}")
        candidate = _inside(source_run, original_path, "replay source snapshot")
        _require(candidate.parent == source_run / "batches" and BATCH_NAME.fullmatch(candidate.name),
                 f"Invalid replay snapshot path: {original_path}")
        valid = candidate.is_file() and _hash(candidate) == digest
        if not valid:
            matches = [(i, x) for i, x in enumerate(errata)
                       if x.get("replay_sha256") == _hash(replay_path)
                       and x.get("original_path") == original_path
                       and x.get("original_sha256") == digest
                       and x.get("source_run") == source_name]
            _require(len(matches) == 1, f"Replay source snapshot mismatch: {name}")
            idx, correction = matches[0]
            _require(idx not in used_errata, f"Erratum consumed more than once: {name}")
            _require(correction.get("run_id") == name and isinstance(correction.get("reason"), str)
                     and correction["reason"].strip(), f"Erratum lacks run_id or reason: {name}")
            candidate = _inside(source_run, correction.get("corrected_path", ""), "corrected snapshot")
            _require(candidate.parent == source_run / "batches" and BATCH_NAME.fullmatch(candidate.name)
                     and candidate.is_file() and _hash(candidate) == digest,
                     f"Erratum corrected snapshot mismatch: {name}")
            used_errata.add(idx)
        current = source_run
    else:
        raise ValueError(f"Replay ancestry cycle at {current.name}")
    _require(len(used_errata) == len(errata), "Unconsumed or unrelated erratum")
    return names


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    args = parser.parse_args()
    print("Verified ancestry: " + " -> ".join(verify_ancestry(args.run)))
