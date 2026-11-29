"""Arrival-v1 decision admission against retained native review records."""

import copy
import json
from pathlib import Path

import pytest

from revision_review import admit_claim_reviews
from permit import permit_reviews
from workbook import load_registers


ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / "artifacts/runs/run-20261128-cost-eligibility"


@pytest.fixture
def review_case():
    state = json.loads((RUN / "batches/batch-1.json").read_bytes())
    source = json.loads((RUN / "sources.json").read_bytes())
    sheets = load_registers(RUN / "retained/registers.xlsx")
    for claim in state["claims"]:
        claim["decision_ids"] = []
        claim.pop("decision_evidence", None)
    return state, sheets, source


def _row(sheets, decision_id):
    return next(row for row in sheets["Review ledger"] if row["Decision reference"] == decision_id)


def _claim(state, claim_id):
    return next(claim for claim in state["claims"] if claim["claim_id"] == claim_id)


def test_return_without_a_repair_request_remains_with_administration(review_case):
    state, sheets, source = review_case
    row = _row(sheets, "D-C21-1-claim-budget_owner-1")
    row["Repair requested"] = None
    issues = {}
    admit_claim_reviews(state, sheets, source, 1, issues)
    issue = issues[row["Decision reference"]]
    assert issue["owner"] == "Travel Administration" and "repair request" in issue["reason"]
    assert row["Decision reference"] not in _claim(state, "C21")["decision_ids"]


def test_conflicting_review_packets_are_owned_even_when_the_last_packet_matches(review_case):
    state, sheets, source = review_case
    packet = next(p for p in sheets["Review packets"] if p["Decision reference"] == "D-C01-1-claim-supervisor-1")
    sheets["Review packets"].insert(0, dict(packet, Client="different client"))
    issues = {}
    admit_claim_reviews(state, sheets, source, 1, issues)
    assert "Conflicting review packets" in issues[packet["Decision reference"]]["reason"]
    assert packet["Decision reference"] not in _claim(state, "C01")["decision_ids"]


def test_invalid_native_outcome_is_owned_without_blocking_valid_claim(review_case):
    state, sheets, source = review_case
    _row(sheets, "D-C02-1-claim-administration-1")["Outcome"] = "approve-ish"
    issues = {}

    admit_claim_reviews(state, sheets, source, 1, issues)

    assert "D-C02-1-claim-administration-1" not in _claim(state, "C02")["decision_ids"]
    assert "invalid" in issues["D-C02-1-claim-administration-1"]["reason"].lower()
    assert "D-C01-1-claim-administration-1" in _claim(state, "C01")["decision_ids"]


def test_conflicting_duplicate_decision_keeps_first_payload_and_is_owned(review_case):
    state, sheets, source = review_case
    original = _row(sheets, "D-C02-1-claim-administration-1")
    conflicting = copy.deepcopy(original)
    conflicting["Reviewer"] = "SUP-01"
    sheets["Review ledger"].append(conflicting)
    issues = {}

    admit_claim_reviews(state, sheets, source, 1, issues)

    assert _claim(state, "C02")["decision_ids"].count(original["Decision reference"]) == 1
    assert "conflicting" in issues[original["Decision reference"]]["reason"].lower()


def test_arrival_permit_equal_time_stages_pass_and_conflicting_replay_fails(review_case):
    _, sheets, source = review_case
    result = permit_reviews(sheets, 1, source, arrival_rules=True)
    assert result["T02"]["finding"] is None

    row = next(row for row in sheets["Review ledger"]
               if row["Decision reference"] == "D-C02-1-permit-administration-1")
    conflict = copy.deepcopy(row)
    conflict["Reviewer"] = "SUP-01"
    sheets["Review ledger"].append(conflict)
    result = permit_reviews(sheets, 1, source, arrival_rules=True)
    assert "D-C02-1-permit-administration-1" in result["T02"]["invalid_decision_ids"]
    assert result["T02"]["finding"] == "permit_unapproved"
    assert result["T10"]["invalid_decision_ids"] == [] and result["T10"]["finding"] == "late_permit"
