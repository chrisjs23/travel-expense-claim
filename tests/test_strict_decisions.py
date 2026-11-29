"""Current-format decision checks against native records and controlled mutations."""

import copy
import json
import shutil
from datetime import timedelta
from pathlib import Path

import pytest

import batch1
import batch2
import later_batches
from first_batch import first_batch
from repair_queue import build_queue


ROOT = Path(__file__).resolve().parents[1]
SOURCE_RUN = ROOT / "artifacts/runs/run-20261128-final-primary"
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


def accepted_claim_ids(snapshot):
    return {request["claim_id"] for request in snapshot["requests"]}


def issue(snapshot, record_id):
    return next(item for item in snapshot["issues"] if item["record_id"] == record_id)


def test_supervisor_reply_before_administration_does_not_authorize_c01(strict_root, monkeypatch):
    def move_reply(sheets):
        administration = decision(sheets, "D-C01-1-claim-administration-1")
        supervisor = decision(sheets, "D-C01-1-claim-supervisor-1")
        supervisor["Decision time (UTC)"] = administration["Decision time (UTC)"] - timedelta(minutes=1)

    snapshot = evaluate(strict_root, monkeypatch, move_reply)
    accepted = accepted_claim_ids(snapshot)
    assert "C01" not in accepted
    assert "C02" in accepted
    problem = issue(snapshot, "D-C01-1-claim-supervisor-1")
    assert problem["claim_id"] == "C01"
    assert problem["owner"]


def test_c02_administration_must_identify_the_source_revisions(strict_root, monkeypatch):
    def remove_directory_revision(sheets):
        row = decision(sheets, "D-C02-1-claim-administration-1")
        row["Source revisions"] = "\n".join(
            revision for revision in row["Source revisions"].splitlines()
            if revision != "DW-D-2")

    snapshot = evaluate(strict_root, monkeypatch, remove_directory_revision)
    accepted = accepted_claim_ids(snapshot)
    assert "C02" not in accepted
    assert "C01" in accepted
    problem = issue(snapshot, "D-C02-1-claim-administration-1")
    assert problem["claim_id"] == "C02"
    assert problem["owner"]


def test_c06_director_packet_requires_budget_owner_position(strict_root, monkeypatch):
    def remove_budget_owner_position(sheets):
        packet = next(item for item in sheets["Review packets"]
                      if item["Decision reference"] == "D-C06-1-claim-director-1")
        packet["Budget owner position"] = None

    snapshot = evaluate(strict_root, monkeypatch, remove_budget_owner_position)
    accepted = accepted_claim_ids(snapshot)
    assert "C06" not in accepted
    assert "C01" in accepted
    problem = issue(snapshot, "D-C06-1-claim-director-1")
    assert problem["claim_id"] == "C06"
    assert problem["owner"]


def test_native_c02_c04_c05_c06_decisions_remain_admissible(strict_root, monkeypatch):
    snapshot = evaluate(strict_root, monkeypatch)
    for claim_id in ("C01", "C02", "C04", "C05", "C06"):
        assert f"F-{claim_id}-accepted" in snapshot["admitted_event_ids"]
        record = claim(snapshot, claim_id)
        assert record["status"] in {"ready", "closed-no-payment", "closed-reimbursed"}
        assert record["decision_ids"]
    assert claim(snapshot, "C05")["authorized_cents"] == 100000
    assert not any("director" in d for d in claim(snapshot, "C05")["decision_ids"])
    assert claim(snapshot, "C06")["authorized_cents"] == 100001
    assert "D-C06-1-claim-director-1" in claim(snapshot, "C06")["decision_ids"]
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


def test_original_permit_exception_preserves_the_finding_and_names_its_evidence(strict_root, monkeypatch):
    from decimal import Decimal

    load = batch1.original_claim_lines

    def with_exception(path):
        originals = load(path)
        originals["C10"]["finance_exception"] = dict(
            claim_id="C10", revision=1, cost_id="COST-10", authorizing_officer="FIN-01",
            allowed_original_amount=Decimal("75.00"), reason="Finance accepted the documented business portion",
            covered_issues="Late permit", cancellation_id=None)
        return originals

    monkeypatch.setattr(batch1, "original_claim_lines", with_exception)
    state = evaluate(strict_root, monkeypatch)
    line, = claim(state, "C10")["lines"]
    assert (line["policy_amount_cents"], line["allowed_cents"], line["permit_finding"]) == (9000, 7500, "late_permit")
    evidence = line["exception_evidence"]
    assert (evidence["source_id"], evidence["page"], evidence["actor"], evidence["resolved_findings"]) == (
        "initial-claims", 10, "FIN-01", ["late_permit"])
    assert claim(state, "C10")["allowed_cents"] == 7500
    assert claim(state, "C25")["allowed_cents"] is None


def test_future_acceptance_with_earlier_business_time_cannot_invalidate_current_reviews(strict_root, monkeypatch):
    def defer_acceptance(sheets):
        event = next(row for row in sheets["Finance activity"] if row["Activity reference"] == "F-C01-accepted")
        event["Arrival batch"] = 2
        event["Activity time (UTC)"] = decision(sheets, "D-C01-1-claim-administration-1")["Decision time (UTC)"] - timedelta(minutes=1)

    state = evaluate(strict_root, monkeypatch, defer_acceptance)
    assert claim(state, "C01")["authorized_cents"] == 10000
    assert "F-C01-accepted" not in state["admitted_event_ids"]
    proposal = next(p for p in state["payment_proposals"] if p["claim_id"] == "C01")
    assert proposal["status"] == "proposed"
    assert "C02" in accepted_claim_ids(state)


def test_late_reply_in_acceptance_batch_preserves_the_earlier_commitment(strict_root, monkeypatch):
    def add_late_return(sheets):
        original = decision(sheets, "D-C01-1-claim-budget_owner-1")
        acceptance = next(r for r in sheets["Finance activity"] if r["Activity reference"] == "F-C01-accepted")
        late = dict(original)
        late["Decision reference"] = "D-C01-late-return"
        late["Outcome"] = "return"
        late["Decision time (UTC)"] = acceptance["Activity time (UTC)"] + timedelta(minutes=1)
        late["Repair requested"] = "Provide the dated receipt for COST-01"
        sheets["Review ledger"].append(late)
        packet = next(p for p in sheets["Review packets"] if p["Decision reference"] == original["Decision reference"])
        sheets["Review packets"].append(dict(packet, **{"Decision reference": late["Decision reference"]}))

    state = evaluate(strict_root, monkeypatch, add_late_return)
    assert "F-C01-accepted" in state["admitted_event_ids"]
    assert "D-C01-late-return" not in claim(state, "C01")["decision_ids"]
    assert "after Finance accepted" in issue(state, "D-C01-late-return")["reason"]
    assert "C02" in accepted_claim_ids(state)


@pytest.mark.parametrize("batch", [1, 2])
def test_early_batch_commands_apply_a_delivered_revision(strict_through_batch_two, monkeypatch, batch):
    read = later_batches.read_updates

    def bring_revision_forward(path):
        updates = read(path)
        revised = next(u for u in updates if u["claim_id"] == "C12" and u["revision"] == 2)
        revised["arrival_batch"] = batch
        return updates

    monkeypatch.setattr(later_batches, "read_updates", bring_revision_forward)
    command = batch1.batch_one if batch == 1 else batch2.batch_two
    _, state = command(strict_through_batch_two, RUN_ID, write=False)
    c12 = claim(state, "C12")
    assert c12["revision"] == 2 and c12["update_source"]["source_id"] == "claim-updates"
    assert c12["decision_ids"] == [] and c12["authorized_cents"] is None
    assert "C12" not in accepted_claim_ids(state)
    assert "C02" in accepted_claim_ids(state)


def test_backdated_conflicting_finance_acceptance_preserves_the_first_request(strict_root, monkeypatch):
    def duplicate_acceptance(sheets):
        first = next(r for r in sheets["Finance activity"] if r["Activity reference"] == "F-C01-accepted")
        replay = dict(first)
        replay["Obligation (EUR)"] = 1
        replay["Activity time (UTC)"] -= timedelta(days=1)
        sheets["Finance activity"].append(replay)

    state = evaluate(strict_root, monkeypatch, duplicate_acceptance)
    request, = [r for r in state["requests"] if r["claim_id"] == "C01"]
    assert request["amount_cents"] == 10000
    assert state["admitted_event_ids"].count("F-C01-accepted") == 1
    assert issue(state, "F-C01-accepted")["owner"] == "Finance"
    assert claim(state, "C01")["status"] == "held"
    assert "C02" in accepted_claim_ids(state)


def test_contradictory_equal_time_replies_hold_only_the_affected_claim(strict_root, monkeypatch):
    def conflicting_return(sheets):
        decision_id = "D-C01-1-claim-budget_owner-1"
        reply = dict(decision(sheets, decision_id))
        reply.update({"Decision reference": "D-C01-conflicting-return", "Outcome": "return",
                      "Repair requested": "Supply the updated funding decision"})
        sheets["Review ledger"].append(reply)
        packet = next(p for p in sheets["Review packets"] if p["Decision reference"] == decision_id)
        sheets["Review packets"].append(dict(packet, **{"Decision reference": reply["Decision reference"]}))

    state = evaluate(strict_root, monkeypatch, conflicting_return)
    finding = issue(state, "D-C01-conflicting-return")
    assert finding["owner"] == "Travel Administration"
    assert finding["conflicting_decision_ids"] == ["D-C01-1-claim-budget_owner-1"]
    assert claim(state, "C01")["authorized_cents"] is None
    assert "C01" not in accepted_claim_ids(state) and "C02" in accepted_claim_ids(state)
