"""Verify all retained pieces, including accessible portions of a partial capture."""

import argparse
import hashlib
import json
from pathlib import Path

from capture import workbook_business_version
from source_inventory import SOURCES, inventory, source_index


def verify(run):
    manifest = json.loads((run / "sources.json").read_bytes())
    if manifest["run_id"] != run.name:
        raise ValueError("Wrong source manifest run ID")
    items = source_index(manifest)
    paths = set()
    for item in items.values():
        if not all(item.get(key) for key in ("source_id", "url", "observed_at", "locator")):
            raise ValueError("Incomplete source provenance")
        if item["status"] == "unavailable":
            if any(item.get(k) is not None for k in ("path", "sha256", "version")) or not item.get("error"):
                raise ValueError("Invalid unavailable portion")
            continue
        relative = Path(item.get("path") or "")
        path = run / relative
        if (item["status"] != "read" or item.get("error") is not None or relative.is_absolute()
                or relative.parts[:1] != ("retained",) or ".." in relative.parts or path.is_symlink()
                or not path.resolve().is_relative_to(run.resolve()) or relative in paths
                or hashlib.sha256(path.read_bytes()).hexdigest() != item["sha256"]):
            raise ValueError(f"Invalid retained binding for {item['source_id']}")
        paths.add(relative)
        if item["source_id"] == "registers" and "business_version" in item:
            version = workbook_business_version(path)
            if version != item["business_version"] or ("http_last_modified" in item and version != item["version"]):
                raise ValueError("Workbook business version differs from retained worksheet labels")
    policy = items["policy"]
    if policy["status"] == "read" and "pieces" in policy:
        blocks = json.loads((run / policy["path"]).read_bytes())["recordMap"]["block"]
        if sorted(policy["pieces"]) != sorted(f"policy-block-{key}" for key in blocks):
            raise ValueError("Policy index and native block inventory differ")
        for key, block in blocks.items():
            piece = items.get(f"policy-block-{key}", {})
            if (piece.get("status") != "read" or piece["url"] != policy["url"]
                    or json.loads((run / piece["path"]).read_bytes()) != block):
                raise ValueError(f"Policy index differs from native block {key}")
    return sum(x["status"] == "read" for x in items.values())


def replay_capture(run):
    """Reinspect the retained portions of a capture without consuming a business batch."""
    verify(run)
    manifest = json.loads((run / "sources.json").read_bytes())
    items = source_index(manifest)
    missing = []
    available = []
    for key, item in items.items():
        if item["status"] == "unavailable":
            missing.append(dict(source_id=key, locator=item["locator"], reason=item["error"]))
            continue
        available.append(key)
        if key in SOURCES:
            try:
                inventory(key, run / item["path"])
            except Exception as exc:
                missing.append(dict(source_id=key, locator=item["locator"], reason=str(exc)))
    return dict(mode="read-only capture replay", run_id=run.name, available=available,
                missing_scope=missing, next_owner="Travel Administration / source owner" if missing else None)


def require_compatible(run, manifest):
    verify(run)
    sources = source_index(manifest)
    unavailable = [f"{s['source_id']} ({s['locator']})" for s in sources.values() if s["status"] != "read"]
    if unavailable:
        raise ValueError("Source incomplete: " + ", ".join(unavailable))
    for kind in sorted(SOURCES):
        details = inventory(kind, run / sources[kind]["path"])
        if kind == "policy" and (details != (manifest["source_version"], manifest["case_clock"])
                                 or details[0] != "POL-2026.2"):
            raise ValueError("Unsupported policy or case clock differs from the retained policy")
    if sources["registers"].get("version") != "SRC-D-3":
        raise ValueError("Unsupported workbook version")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--replay", action="store_true", help="Reinspect available portions and report missing scope")
    args = parser.parse_args()
    if args.replay:
        print(json.dumps(replay_capture(args.run), indent=2))
    else:
        print(f"Verified {verify(args.run)} retained pieces in {args.run}")
