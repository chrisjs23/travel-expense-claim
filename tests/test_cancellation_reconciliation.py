"""Request-bound cancellation reconciliation against retained arrival records."""

import json
import shutil
from pathlib import Path

import pytest

from batch1 import batch_one
from batch2 import batch_two
from first_batch import first_batch
from later_batches import apply_batch
from verify_run import verify_run


ROOT = Path(__file__).resolve().parents[1]
SOURCE_RUN = ROOT / "artifacts/runs/run-20261128-arrival-admission"


@pytest.fixture(scope="module")
def reconciled_states(tmp_path_factory):
    root = tmp_path_factory.mktemp("cancellation-reconciliation")
    run_id = "run-test-cancellation-reconciliation"
    run = root / "artifacts/runs" / run_id
    run.mkdir(parents=True)
    shutil.copytree(SOURCE_RUN / "retained", run / "retained")
    shutil.copy2(ROOT / "snapshot.schema.json", root / "snapshot.schema.json")

    manifest = json.loads((SOURCE_RUN / "sources.json").read_bytes())
    manifest["run_id"] = run_id
    (run / "sources.json").write_text(json.dumps(manifest, indent=2) + "\n")

    first_batch(root, run_id)

    states = []
    _, state = batch_one(root, run_id)
    states.append(state)
    _, state = batch_two(root, run_id)
    states.append(state)
    for batch in (3, 4):
        _, state = apply_batch(root, run_id, batch)
        states.append(state)
    return dict(states=states, root=root, run_id=run_id)


def _claim(snapshot, claim_id):
    return next(claim for claim in snapshot["claims"] if claim["claim_id"] == claim_id)


def _cancellation(snapshot, cancellation_id):
    return next(item for item in snapshot["travel_cancellations"]
                if item["cancellation_id"] == cancellation_id)


def _travel_state(snapshot, trip_id):
    return next(item for item in snapshot["travel_states"] if item["trip_id"] == trip_id)


def _request_finance(cancellation, request_id):
    return next(item for item in cancellation["request_finances"]
                if item["request_id"] == request_id)


def test_tc121_permit_cancellation_tracks_request_until_settlement(reconciled_states):
    _, _, batch_three, batch_four = reconciled_states["states"]

    # TC121 cancels P121 only. Its request arrives after the confirmation,
    # so the open accepted commitment remains unresolved until its settlement.
    tc121_three = _cancellation(batch_three, "TC121")
    assert (tc121_three["target_type"], tc121_three["permit_id"], tc121_three["permit_revision"]) == (
        "permit", "P121", 1)
    assert tc121_three["trip_id"] == "T121" and tc121_three["trip_revision"] == 1
    assert tc121_three["original_request_ids"] == []
    assert tc121_three["request_ids"] == ["REQ-C121"]
    assert tc121_three["financial_status"] == "unresolved"
    finances = _request_finance(tc121_three, "REQ-C121")
    assert {key: finances[key] for key in (
        "accepted_cents", "obligation_cents", "outstanding_cents", "net_paid_cents"
    )} == {"accepted_cents": 2000, "obligation_cents": 2000,
          "outstanding_cents": 2000, "net_paid_cents": 0}
    assert finances["event_ids"] == ["F-C121-accepted"]
    assert finances["transfer_ids"] == finances["refund_ids"] == finances["resolution_event_ids"] == []
    assert _travel_state(batch_three, "T121")["trip_status"] == "active"
    assert _travel_state(batch_three, "T121")["permit_status"] == "cancelled"

    tc121_four = _cancellation(batch_four, "TC121")
    assert tc121_four["financial_status"] == "resolved"
    finances = _request_finance(tc121_four, "REQ-C121")
    assert (finances["outstanding_cents"], finances["net_paid_cents"]) == (0, 2000)
    assert finances["event_ids"] == ["F-C121-accepted", "F-C121-1"]
    assert finances["transfer_ids"] == ["F-C121-1"]
    assert _travel_state(batch_four, "T121")["trip_status"] == "active"
    assert _travel_state(batch_four, "T121")["permit_status"] == "cancelled"


def test_tc018_cancellation_keeps_late_payment_and_reassigned_claim_distinct(reconciled_states):
    batch_four = reconciled_states["states"][3]
    tc018 = _cancellation(batch_four, "TC018")
    assert tc018["target_type"] == "trip" and tc018["request_ids"] == ["REQ-C18"]
    assert tc018["financial_status"] == "unresolved"
    finances = _request_finance(tc018, "REQ-C18")
    assert {key: finances[key] for key in (
        "accepted_cents", "obligation_cents", "outstanding_cents", "net_paid_cents"
    )} == {"accepted_cents": 10000, "obligation_cents": 0,
          "outstanding_cents": 0, "net_paid_cents": 10000}
    assert finances["transfer_ids"] == ["F-C18-3"]
    assert finances["event_ids"] == [
        "F-C18-accepted", "F-C18-1", "F-C18-2", "F-C18-3"
    ]
    assert finances["refund_ids"] == finances["resolution_event_ids"] == []
    assert _travel_state(batch_four, "T18")["trip_status"] == "cancelled"
    assert _travel_state(batch_four, "T18B")["trip_status"] == "active"
    c18 = _claim(batch_four, "C18")
    assert (c18["revision"], c18["trip_id"], c18["status"], c18["paid_cents"]) == (
        2, "T18B", "held", 10000)
    assert c18["missing_review_roles"]
    original = next(item for item in c18["revision_history"] if item["revision"] == 1)
    assert original["trip_id"] == "T18"
    assert any(line["cost_id"] == "COST-18" for line in original["lines"])
    assert original["decision_evidence"]
    request = next(row for row in batch_four["requests"] if row["request_id"] == "REQ-C18")
    assert request["status"] == "cancelled" and request["amount_cents"] == 10000


def test_tc019_refund_and_resolution_are_linked_to_original_transfer(reconciled_states):
    batch_four = reconciled_states["states"][3]
    tc019 = _cancellation(batch_four, "TC019")
    assert tc019["financial_status"] == "resolved"
    finances = _request_finance(tc019, "REQ-C19")
    assert {key: finances[key] for key in (
        "accepted_cents", "obligation_cents", "outstanding_cents", "net_paid_cents"
    )} == {"accepted_cents": 10000, "obligation_cents": 8000,
          "outstanding_cents": 0, "net_paid_cents": 8000}
    assert finances["transfer_ids"] == ["F-C19-1"]
    assert finances["event_ids"] == [
        "F-C19-accepted", "F-C19-1", "F-C19-2", "F-C19-3", "F-C19-4"
    ]
    assert finances["refund_ids"] == ["F-C19-3"]
    assert finances["resolution_event_ids"] == ["F-C19-4"]
    assert [
        {key: link[key] for key in ("refund_id", "transfer_id", "amount_cents")}
        for link in finances["refund_links"]
    ] == [{"refund_id": "F-C19-3", "transfer_id": "F-C19-1", "amount_cents": 2000}]
    assert _claim(batch_four, "C19")["paid_cents"] == 8000


def test_tc122_trip_cancellation_retires_linked_permit(reconciled_states):
    batch_four = reconciled_states["states"][3]

    # TC122 has no claim or Finance request to reconcile.
    tc122 = _cancellation(batch_four, "TC122")
    assert tc122["affected_claim_ids"] == []
    assert tc122["original_request_ids"] == tc122["request_ids"] == []
    assert tc122["request_finances"] == []
    assert tc122["financial_status"] == "no-financial-effect"
    assert _travel_state(batch_four, "T122")["trip_status"] == "cancelled"
    assert _travel_state(batch_four, "T122")["permit_status"] == "cancelled"


def test_verifier_rejects_tampered_cancellation_finance(reconciled_states):
    root = reconciled_states["root"]
    run_id = reconciled_states["run_id"]
    verify_run(root, run_id)

    snapshot_path = root / "artifacts/runs" / run_id / "batches/batch-4.json"
    snapshot = json.loads(snapshot_path.read_bytes())
    cancellation = _cancellation(snapshot, "TC019")
    _request_finance(cancellation, "REQ-C19")["net_paid_cents"] += 1
    snapshot_path.write_text(json.dumps(snapshot, indent=2) + "\n")

    with pytest.raises(ValueError, match="Cancellation request finance differs from native records"):
        verify_run(root, run_id)
