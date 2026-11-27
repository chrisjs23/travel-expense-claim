import json
from pathlib import Path

import pytest

from repair_queue import apply_evidence, build_queue
from repair_queue import review_evidence_validator
from workbook import load_registers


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


def test_routes_missing_facts_and_review_returns_to_responsible_owners():
    snapshot = {
        "run_id": "test", "batch_id": "batch-4",
        "claims": [
            {"claim_id": "C08", "revision": 1, "status": "held", "lines": [
                {"cost_id": "COST-08", "status": "unresolved",
                 "reason": "Settled merchant payment proof missing", "source_ids": ["initial-claims", "receipts"]}]},
            {"claim_id": "C21", "revision": 1, "status": "held", "lines": [],
             "return_review": {"decision_id": "D21", "reason": "Funding review needed",
                               "repair_requested": "Obtain funding decision", "role": "budget_owner",
                               "owner": "LEAD-01", "source_id": "registers"}},
            {"claim_id": "C117", "revision": 1, "status": "held", "lines": [
                {"cost_id": "COST-117", "status": "unresolved",
                 "reason": "Unknown category entertainment; Finance disposition needed",
                 "source_ids": ["initial-claims", "receipts", "registers"]}]},
            {"claim_id": "C119", "revision": 1, "status": "held", "lines": [],
             "missing_review_roles": ["director"]},
        ], "travel_cancellations": [], "issues": [],
    }
    actors = {"C08": {"employee": "EMP-08"}, "C21": {"budget_owner": "LEAD-01"},
              "C117": {"finance": "FIN-03"}, "C119": {"director": "DIR-01"}}
    items = build_queue(snapshot, actors)
    by_subject = {item["subject_id"]: item for item in items}
    assert (by_subject["C08"]["owner"], by_subject["C08"]["expected_source_ids"]) == (
        "EMP-08", ["registers"])
    assert (by_subject["C117"]["owner"], by_subject["C117"]["expected_source_ids"]) == (
        "FIN-03", ["claim-updates"])
    assert by_subject["C21"]["owner"] == "LEAD-01"
    assert by_subject["C21"]["next_action"] == "Obtain funding decision"
    assert by_subject["C119"]["owner"] == "DIR-01"
    assert by_subject["C119"]["required_role"] == "director"


def test_retained_decision_validator_closes_only_proven_approval():
    run = ROOT / "artifacts/runs/run-20261127-stage10-replay"
    snapshot = json.loads((run / "batches/batch-4.json").read_text())
    c02 = next(claim for claim in snapshot["claims"] if claim["claim_id"] == "C02")
    c02["missing_review_roles"] = ["administration", "budget_owner", "supervisor"]
    actors = {"C02": {"administration": "ADMIN-01", "budget_owner": "LEAD-01",
                       "supervisor": "SUP-01"}}
    items = build_queue(snapshot, actors)
    approvals = [item for item in items if item.get("required_role")]
    sheets = load_registers(run / "retained/registers.xlsx")
    validator = review_evidence_validator(snapshot, sheets)
    decision_id = "D-C02-1-claim-administration-1"
    evidence = {"item_id": approvals[0]["item_id"], "subject_id": "C02", "revision": 1,
                "source_id": "registers", "verified": True, "decision_id": decision_id,
                "role": "administration"}
    updated = apply_evidence(approvals, evidence, validator=validator)
    assert sum(item["status"] == "closed" for item in updated) == 1
    assert sum(item["status"] == "open" for item in updated) == 2
    evidence["decision_id"] = "D-C02-1-claim-budget_owner-1"
    with pytest.raises(ValueError):
        apply_evidence(approvals, evidence, validator=validator)
