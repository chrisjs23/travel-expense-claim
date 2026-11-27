"""Second-arrival Finance reconciliation against retained workbook evidence."""

import hashlib
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from batch2 import batch_two


ROOT = Path(__file__).resolve().parents[1]
RUN_ID = "run-20261127-stage4-replay"
RUN = ROOT / "artifacts/runs" / RUN_ID


def test_batch_two_sealed_links_and_event_boundary():
    snapshot = json.loads((RUN / "batches/batch-2.json").read_text())
    Draft202012Validator(json.loads((ROOT / "snapshot.schema.json").read_text())).validate(snapshot)
    for field in ("predecessor", "source_binding"):
        path = RUN / "batches" / snapshot[field]["path"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == snapshot[field]["sha256"]
    prior = json.loads((RUN / "batches/batch-1.json").read_text())
    assert snapshot["admitted_event_ids"][:100] == prior["admitted_event_ids"]
    assert len(snapshot["admitted_event_ids"]) == 200
    assert len(set(snapshot["admitted_event_ids"])) == 200
    assert all(event.startswith("F-") for event in snapshot["admitted_event_ids"][100:])
    assert not any(event.startswith("TC") for event in snapshot["admitted_event_ids"])
    assert len(snapshot["claims"]) == len(prior["claims"]) == 120


def test_reconciliation_closure_and_exceptions():
    snapshot = json.loads((RUN / "batches/batch-2.json").read_text())
    claims = {item["claim_id"]: item for item in snapshot["claims"]}
    requests = {item["request_id"]: item for item in snapshot["requests"]}
    issues = {item["record_id"]: item for item in snapshot["issues"]}
    assert sum(item["status"] == "closed-reimbursed" for item in claims.values()) == 93
    for claim_id, amount in (("C01", 10000), ("C02", 54000)):
        claim = claims[claim_id]
        assert (claim["allowed_cents"], claim["paid_cents"], claim["balance_cents"]) == (amount, amount, 0)
        assert claim["status"] == "closed-reimbursed" and claim["next_owner"] is None
        assert requests[f"REQ-{claim_id}"]["status"] == "settled"
    assert (claims["C16"]["paid_cents"], claims["C16"]["balance_cents"]) == (4000, 6000)
    assert (claims["C120"]["paid_cents"], claims["C120"]["balance_cents"]) == (3000, 4500)
    assert claims["C16"]["status"] == claims["C120"]["status"] == "pending"
    assert requests["REQ-C16"]["status"] == requests["REQ-C120"]["status"] == "accepted"
    assert (claims["C20"]["paid_cents"], claims["C20"]["balance_cents"]) == (11000, -1000)
    assert claims["C20"]["status"] == "held" and issues["finance-C20-overpayment"]["owner"] == "Finance"
    assert claims["C17"]["paid_cents"] == 0 and claims["C17"]["status"] == "held"
    assert requests["REQ-C17"]["status"] == "held"
    assert claims["C18"]["paid_cents"] == 0 and claims["C18"]["status"] == "held"
    assert requests["REQ-C18"]["status"] == "cancel-pending"
    for claim_id in ("C110", "C111"):
        assert claims[claim_id]["paid_cents"] == 2500
        assert claims[claim_id]["allowed_cents"] is None
        assert claims[claim_id]["balance_cents"] is None
        assert claims[claim_id]["status"] == "held"
        assert issues[f"finance-{claim_id}-unknown-entitlement"]["owner"] == "Finance"


def test_cancellation_confirmation_keeps_financial_effect_separate():
    snapshot = json.loads((RUN / "batches/batch-2.json").read_text())
    cancellations = {item["cancellation_id"]: item for item in snapshot["travel_cancellations"]}
    claims = {item["claim_id"]: item for item in snapshot["claims"]}
    assert set(cancellations) == {"TC121", "TC122", "TC018"}
    assert all(item["status"] == "confirmed" for item in cancellations.values())
    assert cancellations["TC122"]["financial_status"] == "no-financial-effect"
    assert cancellations["TC122"]["affected_claim_ids"] == []
    assert cancellations["TC122"]["next_owner"] is None
    assert cancellations["TC121"]["financial_status"] == "unresolved"
    assert cancellations["TC018"]["financial_status"] == "unresolved"
    assert cancellations["TC018"]["original_request_ids"] == ["REQ-C18"]
    assert claims["C18"]["status"] == "held" and claims["C121"]["status"] == "held"
    assert set(cancellations["TC018"]["admitted_cancellation_event_ids"]) == {
        "TC018-requested", "TC018-confirmed"}


def test_batch_two_is_reproducible_and_does_not_overwrite():
    path, computed = batch_two(ROOT, RUN_ID, write=False)
    assert computed == json.loads(path.read_text())
    with pytest.raises(FileExistsError):
        batch_two(ROOT, RUN_ID, write=True)
