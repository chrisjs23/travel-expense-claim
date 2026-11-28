"""Check the run identity, manifest and every prior link before sealing a batch."""

import hashlib
import json

from jsonschema import Draft202012Validator


def business_layout(manifest):
    return any(item["source_id"] == "registers" and "http_last_modified" in item
               for item in manifest["files"])


def intake_path(run, manifest):
    directory = "workpapers" if business_layout(manifest) else "batches"
    return run / directory / "batch-1-intake.json"


def file_link(path):
    return {"path": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def check_prefix(run, manifest, preceding):
    if not business_layout(manifest):
        return
    manifest_path = run / "sources.json"
    if manifest_path.is_symlink() or manifest["run_id"] != run.name:
        raise ValueError("Source manifest belongs to a different run")
    source_link = dict(file_link(manifest_path), path="../sources.json")
    for item in manifest["files"]:
        if item["status"] != "read":
            raise ValueError(f"Source incomplete: {item['source_id']} ({item['locator']})")
        path = run / item["path"]
        if (not path.resolve().is_relative_to((run / "retained").resolve()) or path.is_symlink()
                or file_link(path)["sha256"] != item["sha256"]):
            raise ValueError(f"Source hash or path mismatch: {item['source_id']}")
    schema = run.parents[2] / "snapshot.schema.json"
    validator = Draft202012Validator(json.loads(schema.read_bytes()))
    workpaper = intake_path(run, manifest)
    workpaper_link = dict(file_link(workpaper), path=workpaper.relative_to(run).as_posix())
    prior = None
    for number in range(preceding + 1):
        path = run / "batches" / f"batch-{number}.json" if number else intake_path(run, manifest)
        if path.is_symlink() or path.parent.is_symlink():
            raise ValueError(f"Invalid snapshot path: {path}")
        state = json.loads(path.read_bytes())
        if (state.get("run_id") != run.name or state.get("batch_id") != path.stem
                or state.get("source_binding") != source_link or state.get("predecessor") != prior):
            raise ValueError(f"Invalid snapshot identity, source binding or predecessor in {path.name}")
        validator.validate(state)
        if number:
            if state.get("intake_workpaper") != workpaper_link:
                raise ValueError(f"Invalid intake workpaper binding in {path.name}")
            prior = file_link(path)
