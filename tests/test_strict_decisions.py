"""Current-format decision checks against native records and controlled mutations."""

import copy
import json
import shutil
from pathlib import Path

import pytest

import batch1
import batch2
import later_batches
from first_batch import first_batch
from repair_queue import build_queue


ROOT = Path(__file__).resolve().parents[1]
SOURCE_RUN = ROOT / "artifacts/runs/run-20261128-repair-cases"
RUN_ID = "run-strict-decisions"


@pytest.fixture(scope="module")
def strict_root(tmp_path_factory):
    root = tmp_path_factory.mktemp("strict-decisions")
    run = root / "artifacts/runs" / RUN_ID
    run.mkdir(parents=True)
    shutil.copytree(SOURCE_RUN / "retained", run / "retained")
    shutil.copy2(ROOT / "snapshot.schema.json", root / "snapshot.schema.json")
    manifest = json.loads((SOURCE_RUN / "sources.json").read_text())
    manifest["run_id"] = RUN_ID
    registers = next(item for item in manifest["files"] if item["source_id"] == "registers")
    registers["version"] = "SRC-D-3"
    registers["http_last_modified"] = "2026-11-27T20:10:56Z"
    (run / "sources.json").write_text(json.dumps(manifest, indent=2) + "\n")
    first_batch(root, RUN_ID)
    return root


@pytest.fixture(scope="module")
def strict_through_batch_two(strict_root):
    batch1.batch_one(strict_root, RUN_ID)
    batch2.batch_two(strict_root, RUN_ID)
    return strict_root


def evaluate(strict_root, monkeypatch, mutate=None):
    original = batch1.load_registers

    def load(path):
        sheets = original(path)
        if mutate:
            mutate(sheets)
        return sheets

    monkeypatch.setattr(batch1, "load_registers", load)
    _, snapshot = batch1.batch_one(strict_root, RUN_ID, write=False)
    return snapshot


def claim(snapshot, claim_id):
    return next(item for item in snapshot["claims"] if item["claim_id"] == claim_id)


def decision(sheets, decision_id):
    return next(row for row in sheets["Review ledger"]
                if row["Decision reference"] == decision_id)


def test_native_c02_c04_c05_c06_decisions_remain_admissible(strict_root, monkeypatch):
    snapshot = evaluate(strict_root, monkeypatch)
    for claim_id in ("C02", "C04", "C05", "C06"):
        record = claim(snapshot, claim_id)
        assert record["status"] in {"ready", "closed-no-payment", "closed-reimbursed"}
        assert record["decision_ids"]
    c04_roles = {"D-C04-1-claim-budget_owner-supervisor-1"}
    assert c04_roles <= set(claim(snapshot, "C04")["decision_ids"])
    assert snapshot["permit_reviews"]["T02"]["finding"] is None
    c01_evidence = claim(snapshot, "C01")["decision_evidence"]
    assert c01_evidence
    assert c01_evidence[0]["source_revisions"] == ["DW-D-2", "POL-2026.2", "SRC-D-3"]
    assert c01_evidence[0]["locally_calculated_entitlement_cents"] == 10000
    assert c01_evidence[0]["reviewer_claim_amount_cents"] is None
    assert "Not recorded" in c01_evidence[0]["reviewer_claim_amount_basis"]


@pytest.mark.parametrize("change", ["actor", "source", "time", "amount"])
def test_current_claim_decision_mutations_are_rejected(strict_root, monkeypatch, change):
    def mutate(sheets):
        row = decision(sheets, "D-C01-1-claim-administration-1")
        packet = next(item for item in sheets["Review packets"]
                      if item["Decision reference"] == row["Decision reference"])
        if change == "actor":
            row["Reviewer"] = "SUP-01"
        elif change == "source":
            row["Source revisions"] = "POL-2026.2"
        elif change == "time":
            row["Decision time (UTC)"] = row["Decision time (UTC)"].replace(day=16, month=11)
        elif change == "amount":
            packet["Reviewed estimate (EUR)"] = 99.0

    snapshot = evaluate(strict_root, monkeypatch, mutate)
    record = claim(snapshot, "C01")
    assert record["status"] == "held"
    assert any(issue["record_id"] == "D-C01-1-claim-administration-1"
               for issue in snapshot["issues"])


@pytest.mark.parametrize("packet_change", ["purpose", "permit", "matching_estimate"])
def test_claim_packet_facts_cannot_substitute_permit_estimate_for_reviewed_amount(
        strict_root, monkeypatch, packet_change):
    def mutate(sheets):
        packet = next(item for item in sheets["Review packets"]
                      if item["Decision reference"] == "D-C01-1-claim-administration-1")
        if packet_change == "purpose":
            packet["Business purpose"] = "Different purpose"
        elif packet_change == "permit":
            packet["Permit reference"] = "P-OTHER"
        else:
            # This equals C01's locally calculated entitlement. It remains a
            # permit-only estimate and does not establish what claim amount
            # the reviewer saw.
            packet["Reviewed estimate (EUR)"] = 100.0

    snapshot = evaluate(strict_root, monkeypatch, mutate)
    record = claim(snapshot, "C01")
    assert record["status"] == "held"
    issue = next(issue for issue in snapshot["issues"]
                 if issue["record_id"] == "D-C01-1-claim-administration-1")
    if packet_change == "matching_estimate":
        assert "permit-only Reviewed estimate" in issue["reason"]


def test_claimant_must_match_linked_trip_employee(strict_root, monkeypatch):
    def mutate(sheets):
        next(row for row in sheets["Trips"] if row["Trip reference"] == "T01")["Employee ID"] = "EMP-02"

    snapshot = evaluate(strict_root, monkeypatch, mutate)
    assert claim(snapshot, "C01")["status"] == "held"
    assert any(issue["record_id"] == "C01" and "Claimant identity" in issue["reason"]
               for issue in snapshot["issues"])


@pytest.mark.parametrize("permit_change", ["actor", "source", "subject", "revision", "packet", "purpose", "time"])
def test_invalid_permit_review_has_travel_administration_owner(strict_root, monkeypatch, permit_change):
    def mutate(sheets):
        row = decision(sheets, "D-C02-1-permit-administration-1")
        packet = next(item for item in sheets["Review packets"]
                      if item["Decision reference"] == row["Decision reference"])
        if permit_change == "actor":
            row["Reviewer"] = "SUP-01"
        elif permit_change == "source":
            row["Source revisions"] = "POL-2026.2"
        elif permit_change == "subject":
            row["Subject reference"] = "P-OTHER"
        elif permit_change == "revision":
            row["Revision"] = 99
        elif permit_change == "packet":
            packet["Permit reference"] = "P-OTHER"
        elif permit_change == "purpose":
            packet["Business purpose"] = "Different purpose"
        else:
            row["Decision time (UTC)"] = None

    snapshot = evaluate(strict_root, monkeypatch, mutate)
    permit = snapshot["permit_reviews"]["T02"]
    assert permit["finding"] == "permit_unapproved"
    assert "D-C02-1-permit-administration-1" in permit["invalid_decision_ids"]
    assert claim(snapshot, "C02")["status"] == "held", claim(snapshot, "C02")
    item = next(item for item in build_queue(snapshot)
                if item["subject_id"] == "C02" and
                item["item_id"].endswith(":permit-review"))
    assert item["owner"] == "Travel Administration"
    assert "D-C02-1-permit-administration-1" in item["missing_fact"]


def test_current_update_can_correct_employee_and_requires_fresh_reviews(
        strict_through_batch_two, monkeypatch):
    before_path = (strict_through_batch_two / "artifacts/runs" / RUN_ID
                   / "batches/batch-2.json")
    before = json.loads(before_path.read_text())
    old_c19 = claim(before, "C19")
    original = later_batches.read_updates

    def corrected_employee(path):
        updates = original(path)
        update = next(item for item in updates
                      if item["claim_id"] == "C19" and item["revision"] == 2)
        update["employee_id"] = "EMP-02"
        update["trip_id"] = "T04"
        update["trip_revision"] = 1
        return updates

    monkeypatch.setattr(later_batches, "read_updates", corrected_employee)
    _, after = later_batches.apply_batch(strict_through_batch_two, RUN_ID, 3, write=False)
    revised = claim(after, "C19")
    assert revised["revision"] == 2
    assert revised["trip_id"] == "T04"
    assert revised["decision_ids"] == []
    assert revised["status"] == "held"
    assert revised["paid_cents"] == old_c19["paid_cents"]
    assert any(issue["record_id"] == "D-C19-2-claim-administration-3"
               for issue in after["issues"])


def test_current_update_after_case_date_is_not_applied(strict_through_batch_two, monkeypatch):
    original = later_batches.read_updates

    def future_update(path):
        updates = original(path)
        update = next(item for item in updates
                      if item["claim_id"] == "C19" and item["revision"] == 2)
        update["submitted_date"] = update["submitted_date"].replace(month=11, day=16)
        return updates

    monkeypatch.setattr(later_batches, "read_updates", future_update)
    _, after = later_batches.apply_batch(strict_through_batch_two, RUN_ID, 3, write=False)
    assert claim(after, "C19")["revision"] == 1
    assert any(issue["record_id"] == "update-C19-r2" for issue in after["issues"])


def test_current_revision_decision_after_its_acceptance_is_owned(strict_through_batch_two, monkeypatch):
    original = later_batches.load_registers

    def add_late_approval(path):
        sheets = original(path)
        row = copy.deepcopy(decision(sheets, "D-C01-1-claim-administration-1"))
        packet = copy.deepcopy(next(item for item in sheets["Review packets"]
                                    if item["Decision reference"] == row["Decision reference"]))
        row["Decision reference"] = "D-C01-1-claim-administration-late"
        row["Arrival batch"] = 3
        row["Decision time (UTC)"] = row["Decision time (UTC)"].replace(month=11, day=14)
        packet["Decision reference"] = row["Decision reference"]
        sheets["Review ledger"].append(row)
        sheets["Review packets"].append(packet)
        return sheets

    monkeypatch.setattr(later_batches, "load_registers", add_late_approval)
    _, after = later_batches.apply_batch(strict_through_batch_two, RUN_ID, 3, write=False)
    assert "D-C01-1-claim-administration-late" not in claim(after, "C01")["decision_ids"]
    issue = next(item for item in after["issues"]
                 if item["record_id"] == "D-C01-1-claim-administration-late")
    assert issue["owner"] == "Travel Administration"
    assert "after Finance accepted" in issue["reason"]
