import json
from pathlib import Path

import pytest

from repair_queue import apply_evidence, build_queue


ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT / "artifacts/runs/run-20261127-stage2-verified/batches/batch-1.json"


def queue():
    return build_queue(
        json.loads(SNAPSHOT.read_text()),
        actors={"C08": {"employee": "EMP-01"}, "C09": {"employee": "EMP-01"},
                "C110": {"finance": "FIN-01"}},
        facts_by_cost={"COST-08": {"receipt": True, "merchant": False}},
    )


def test_builds_line_and_distinct_return_items_for_examples():
    items = queue()
    by_subject = {}
    for item in items:
        by_subject.setdefault(item["subject_id"], []).append(item)

    assert len(by_subject["C08"]) == 1
    c08_line = next(item for item in by_subject["C08"] if ":line:" in item["item_id"])
    assert c08_line["source_ids"] == ["initial-claims", "receipts"]
    assert c08_line["reason"] == "Settled merchant payment proof missing"
    assert c08_line["expected_source_ids"] == ["registers"]
    assert len(by_subject["C09"]) == 1
    assert "Please supply the revised trip evidence" in by_subject["C09"][0]["reason"]
    assert len(by_subject["C110"]) == 1
    assert any("Exact Finance FX rate" in item["reason"] for item in by_subject["C110"])
    assert all(item["status"] == "open" for item in items)


def test_partial_verified_response_closes_only_exact_item():
    items = queue()
    c08 = next(item for item in items if item["subject_id"] == "C08")
    updated = apply_evidence(items, {
        "item_id": c08["item_id"], "subject_id": "C08", "revision": 1,
        "source_id": "registers", "verified": True,
    }, validator=lambda record, item: record["item_id"] == item["item_id"])
    assert next(item for item in updated if item["item_id"] == c08["item_id"])["status"] == "closed"
    assert all(item["status"] == "open" for item in updated if item["item_id"] != c08["item_id"])
    assert all(item["status"] == "open" for item in items)


@pytest.mark.parametrize("changes", [
    {"subject_id": "C09"},
    {"revision": 2},
    {"source_id": "initial-claims"},
    {"verified": False},
])
def test_rejects_mismatched_or_unverified_evidence(changes):
    items = queue()
    c08 = next(item for item in items if item["subject_id"] == "C08")
    evidence = {"item_id": c08["item_id"], "subject_id": "C08", "revision": 1,
                "source_id": "registers", "verified": True}
    evidence.update(changes)
    with pytest.raises(ValueError):
        apply_evidence(items, evidence,
                       validator=lambda record, item: record["item_id"] == item["item_id"])


def test_unvalidated_evidence_cannot_close_item():
    items = queue()
    c08 = next(item for item in items if item["subject_id"] == "C08")
    with pytest.raises(ValueError):
        apply_evidence(items, {"item_id": c08["item_id"], "subject_id": "C08",
                               "revision": 1, "source_id": "registers",
                               "verified": True})


def test_rejects_unknown_item():
    with pytest.raises(ValueError, match="Unknown queue item"):
        apply_evidence(queue(), {"item_id": "unknown", "subject_id": "C08", "revision": 1,
                                 "source_id": "initial-claims", "verified": True})
