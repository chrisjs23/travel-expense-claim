import hashlib
import json
from pathlib import Path

from jsonschema import Draft202012Validator


ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / "artifacts/runs/run-20261127-stage2-verified"


def test_batch_one_integrity_and_source_boundary():
    snapshot = json.loads((RUN / "batches/batch-1.json").read_text())
    schema = json.loads((ROOT / "snapshot.schema.json").read_text())
    Draft202012Validator(schema).validate(snapshot)
    predecessor = RUN / "batches" / snapshot["predecessor"]["path"]
    assert hashlib.sha256(predecessor.read_bytes()).hexdigest() == snapshot["predecessor"]["sha256"]
    source = RUN / "batches" / snapshot["source_binding"]["path"]
    assert hashlib.sha256(source.read_bytes()).hexdigest() == snapshot["source_binding"]["sha256"]
    assert len(snapshot["claims"]) == 120
    assert sum(len(row["lines"]) for row in snapshot["claims"]) == 200
    assert len(snapshot["requests"]) == 100
    assert len(snapshot["admitted_event_ids"]) == 100
    assert len(snapshot["travel_cancellations"]) == 2
    assert sum(row["status"] == "ready" for row in snapshot["claims"]) == 98
    assert sum(row["status"] == "held" for row in snapshot["claims"]) == 20
    assert sum(line["status"] == "supported" for row in snapshot["claims"]
               for line in row["lines"]) == 185
    assert len({row["request_id"] for row in snapshot["requests"]}) == 100
    assert len(set(snapshot["admitted_event_ids"])) == 100
    assert all(event.endswith("-accepted") for event in snapshot["admitted_event_ids"])
    claims = {row["claim_id"]: row for row in snapshot["claims"]}
    assert all(claims[request["claim_id"]]["allowed_cents"] == request["amount_cents"]
               for request in snapshot["requests"]
               if claims[request["claim_id"]]["status"] == "ready")
    assert {row["cancellation_id"] for row in snapshot["travel_cancellations"]} == {"TC121", "TC122"}
    cancellation = {row["cancellation_id"]: row for row in snapshot["travel_cancellations"]}
    assert cancellation["TC121"]["financial_status"] == "unresolved"
    assert cancellation["TC121"]["issue_record_ids"] == ["cancellation-TC121-costs"]
    assert cancellation["TC122"]["financial_status"] == "no-financial-effect"
    assert all(row["status"] == "requested" and row["confirmed_at"] is None
               for row in snapshot["travel_cancellations"])
    assert {row["record_id"] for row in snapshot["issues"]} == {
        f"claim-{row['claim_id']}-r{row['revision']}" for row in snapshot["claims"]
        if row["status"] == "held"
    } | {"cancellation-TC121-costs"}


def test_boundary_amounts_and_holds():
    snapshot = json.loads((RUN / "batches/batch-1.json").read_text())
    claims = {row["claim_id"]: row for row in snapshot["claims"]}
    assert claims["C01"]["allowed_cents"] == 10000
    assert claims["C02"]["allowed_cents"] == 54000
    assert claims["C05"]["allowed_cents"] == 100000
    assert claims["C06"]["allowed_cents"] == 100001
    assert not any("director" in decision for decision in claims["C05"]["decision_ids"])
    assert any("director" in decision for decision in claims["C06"]["decision_ids"])
    assert claims["C09"]["status"] == "held"
    assert claims["C13"]["status"] == "withdrawn"
    assert claims["C14"]["status"] == "rejected"
    assert claims["C110"]["status"] == "held"
    assert claims["C111"]["status"] == "held"
    assert claims["C121"]["status"] == "held"
    assert "C24" not in claims
