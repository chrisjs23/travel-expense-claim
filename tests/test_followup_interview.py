"""Keep the updated interview answer distinct from facts in retained packets."""

import hashlib
import json
from pathlib import Path

from full_delivery import _report
from receipts import load_receipts
from review_context import record_decision_evidence
from workbook import load_registers


ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / "artifacts/runs/run-20261128-arrival-admission"
INTERVIEW = ROOT / "interviews/project-d-travel-expense-claim-20261129-0428.md"


def test_new_run_report_cites_followup_and_describes_retained_packet_gap():
    snapshots = [json.loads(path.read_bytes()) for path in sorted((RUN / "batches").glob("batch-*.json"))]
    snapshots[-1]["cancellation_reconciliation"] = "request-bound"
    queues = [json.loads((RUN / f"repair-queue-batch-{number}.json").read_bytes())
              for number in range(1, 5)]
    history = json.loads((RUN / "repair-queue-history.json").read_bytes())
    manifest = json.loads((RUN / "sources.json").read_bytes())
    files = {item["source_id"]: item for item in manifest["files"]}
    sheets = load_registers(RUN / files["registers"]["path"])
    receipts = load_receipts(RUN / files["receipts"]["path"])

    report = _report(RUN, snapshots, queues, history, sheets, files["registers"], receipts).decode()

    digest = hashlib.sha256(INTERVIEW.read_bytes()).hexdigest()
    assert "DW-D-2` as the business workflow contract" in report
    assert "Review packets in the Decisions workbook" in report
    assert "the reviewer-visible claim amount therefore remains unrecorded" in report.lower()
    assert "SHA-256 `" + digest + "`" in report
    assert "Ask the lead or facilitator for the authoritative mapping" not in report


def test_followup_decision_evidence_keeps_unknown_reviewer_amount_separate():
    claim = {"allowed_cents": 100_001}
    decision = {
        "Decision reference": "D-C06-1-claim-director-1",
        "Source revisions": "DW-D-2\nPOL-2026.2\nSRC-D-3",
        "Revision": 1,
    }

    record_decision_evidence(claim, decision, followup_interview=True)

    evidence, = claim["decision_evidence"]
    assert evidence["locally_calculated_entitlement_cents"] == 100_001
    assert evidence["reviewer_claim_amount_cents"] is None
    assert evidence["reviewer_claim_amount_source"].endswith("#L283-L295")
    assert "retained packet" in evidence["reviewer_claim_amount_basis"]
