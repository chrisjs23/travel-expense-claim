"""Prior-cost checks preserve a link to its settled original obligation."""

import json
import shutil
from pathlib import Path

import pytest

import batch2
import later_batches
from batch1 import batch_one
from first_batch import first_batch

from prior_cost import apply_prior_cost


ROOT = Path(__file__).resolve().parents[1]
SOURCE_RUN = ROOT / "artifacts/runs/run-20261128-final-primary"


def scratch_before_batch_three(tmp_path):
    run_id = "prior-cost-test"
    run = tmp_path / "artifacts/runs" / run_id
    run.mkdir(parents=True)
    shutil.copy2(ROOT / "snapshot.schema.json", tmp_path / "snapshot.schema.json")
    manifest = json.loads((SOURCE_RUN / "sources.json").read_bytes())
    manifest["run_id"] = run_id
    (run / "sources.json").write_text(json.dumps(manifest))
    shutil.copytree(SOURCE_RUN / "retained", run / "retained")
    first_batch(tmp_path, run_id)
    batch_one(tmp_path, run_id)
    batch2.batch_two(tmp_path, run_id)
    return tmp_path, run_id


def evidence():
    return dict(cost_id="COST-03", status="supported", allowed_cents=20000,
                policy_amount_cents=20000, findings=[], source_ids=["claim-updates", "registers"])


def prior_records():
    proposal = dict(request_id="REQ-C03", claim_id="C03", revision=1,
                    trip_id="T03", trip_revision=1, employee_id="EMP-01",
                    cost_ids=["COST-03"], cost_amounts_cents={"COST-03": 20000},
                    amount_cents=20000, payee="EMP-01", currency="EUR",
                    decision_ids=["D-C03"], status="accepted")
    request = dict(request_id="REQ-C03", claim_id="C03", revision=1,
                   amount_cents=20000, payee="EMP-01", currency="EUR",
                   decision_ids=["D-C03"], status="settled")
    update = dict(claim_id="C24", employee_id="EMP-01", trip_id="T03",
                  trip_revision=1, related_earlier_claims=["C03"])
    return proposal, request, update


def test_same_claim_earlier_revision_is_not_a_prior_cost():
    proposal, request, update = prior_records()
    update["claim_id"] = "C03"
    finding = evidence()

    apply_prior_cost(finding, update, [proposal], {"REQ-C03": request},
                     {"REQ-C03": 20000})

    assert finding["status"] == "supported" and finding["allowed_cents"] == 20000


def test_missing_cost_amount_basis_is_held_and_keeps_other_findings():
    proposal, request, update = prior_records()
    proposal.pop("cost_amounts_cents")
    finding = dict(evidence(), findings=["Late filing requires version-bound Finance exception"])

    apply_prior_cost(finding, update, [proposal], {"REQ-C03": request},
                     {"REQ-C03": 20000})

    assert finding["status"] == "unresolved" and finding["owner"] == "Finance"
    assert finding["findings"][0] == "Late filing requires version-bound Finance exception"
    assert any("REQ-C03" in reason for reason in finding["findings"])


def test_retained_c24_prepaid_cost_is_linked_and_excluded(tmp_path):
    root, run_id = scratch_before_batch_three(tmp_path)

    _, snapshot = later_batches.apply_batch(root, run_id, 3, write=False)

    c24 = next(claim for claim in snapshot["claims"] if claim["claim_id"] == "C24")
    prepaid, new = c24["lines"]
    assert (prepaid["cost_id"], prepaid["status"], prepaid["allowed_cents"],
            prepaid["prior_claim_id"], prepaid["prior_request_id"],
            prepaid["prior_cost_amount_cents"], prepaid["prior_net_paid_cents"]) == (
        "COST-03", "excluded", 0, "C03", "REQ-C03", 20000, 20000)
    assert (new["cost_id"], new["status"], new["allowed_cents"]) == (
        "COST-24", "supported", 5000)


@pytest.mark.parametrize("related", [[], ["C04"]])
def test_retained_cost_with_missing_or_wrong_claim_link_is_owned_by_finance(tmp_path, monkeypatch, related):
    root, run_id = scratch_before_batch_three(tmp_path)
    original = later_batches.read_updates

    def omit_relationship(path):
        updates = original(path)
        update = next(item for item in updates if item["claim_id"] == "C24")
        update["related_earlier_claims"] = related
        return updates

    monkeypatch.setattr(later_batches, "read_updates", omit_relationship)
    _, snapshot = later_batches.apply_batch(root, run_id, 3, write=False)

    c24 = next(claim for claim in snapshot["claims"] if claim["claim_id"] == "C24")
    prepaid = c24["lines"][0]
    assert (prepaid["status"], prepaid["allowed_cents"], prepaid["owner"]) == (
        "unresolved", None, "Finance")
    assert prepaid["prior_request_candidates"] == ["REQ-C03"]
    assert c24["allowed_cents"] is None
    assert c24["lines"][1]["allowed_cents"] == 5000
    assert not any(r["claim_id"] == "C24" for r in snapshot["requests"])
    assert any(r["claim_id"] == "C01" for r in snapshot["requests"])


def test_retained_cost_with_partial_settlement_is_owned_by_finance(tmp_path, monkeypatch):
    load = batch2.load_registers

    def partial_settlement(path):
        sheets = load(path)
        event = next(r for r in sheets["Finance activity"] if r["Activity reference"] == "F-C03-1")
        event["Amount (EUR)"] = 100
        return sheets

    monkeypatch.setattr(batch2, "load_registers", partial_settlement)
    monkeypatch.setattr(later_batches, "load_registers", partial_settlement)
    root, run_id = scratch_before_batch_three(tmp_path)
    _, snapshot = later_batches.apply_batch(root, run_id, 3, write=False)

    c24 = next(claim for claim in snapshot["claims"] if claim["claim_id"] == "C24")
    prepaid = c24["lines"][0]
    assert (prepaid["status"], prepaid["allowed_cents"], prepaid["owner"]) == (
        "unresolved", None, "Finance")
    assert prepaid["prior_request_candidates"] == ["REQ-C03"]
