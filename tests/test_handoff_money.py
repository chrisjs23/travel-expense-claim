"""Financial handoff totals against retained batch snapshots and Finance rows."""

import json
from pathlib import Path

from handoff_money import handoff_totals, record_authorized_balances
from workbook import load_registers


ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / "artifacts/runs/run-20261127-stage10-replay"


def batch(number):
    return json.loads((RUN / f"batches/batch-{number}.json").read_text())


def test_batch_two_reports_accepted_commitments_and_partial_balances():
    totals = handoff_totals(batch(2), load_registers(RUN / "retained/registers.xlsx"))

    assert totals["accepted_cents"] > totals["paid_cents"]
    assert totals["outstanding_accepted_cents"] > 0
    assert totals["outstanding_requests"]
    assert {row["request_id"] for row in totals["outstanding_requests"]} >= {
        "REQ-C16", "REQ-C18", "REQ-C120"
    }
    assert all(row["outstanding_cents"] > 0 for row in totals["outstanding_requests"])


def test_batch_four_separates_authorized_payment_from_late_c18_transfer():
    snapshot = batch(4)
    totals = handoff_totals(snapshot, load_registers(RUN / "retained/registers.xlsx"))
    c18 = next(row for row in snapshot["claims"] if row["claim_id"] == "C18")

    assert c18["paid_cents"] == 10000 and c18["status"] == "held"
    assert totals["paid_without_current_authority_cents"] == 10000
    assert totals["outstanding_accepted_cents"] == 0
    assert totals["outstanding_requests"] == []
    assert totals["authorized_cents"] - totals["paid_cents"] == totals["difference_cents"]


def test_same_event_redelivery_contributes_once():
    snapshot = batch(4)
    sheets = load_registers(RUN / "retained/registers.xlsx")
    before = handoff_totals(snapshot, sheets)
    duplicate = next(row.copy() for row in sheets["Finance activity"]
                     if row["Activity reference"] == "F-C01-1" and row["Arrival batch"] == 4)
    sheets["Finance activity"].append(duplicate)

    assert handoff_totals(snapshot, sheets) == before


def test_authorized_finance_hold_is_only_counted_once():
    snapshot = {"claims": [{"claim_id": "C", "status": "held", "allowed_cents": 1000,
                            "authorized_cents": 1000}], "requests": [], "admitted_event_ids": []}
    totals = handoff_totals(snapshot, {})
    assert totals["authorized_cents"] == totals["difference_cents"] == 1000
    assert totals["held_estimate_cents"] == 0


def test_old_transfer_stays_on_original_request_after_new_revision_is_approved():
    snapshot = {"balance_basis": "current-authorization", "claims": [
        {"claim_id": "C", "revision": 2, "status": "ready", "authorized_cents": 10000, "paid_cents": 10000}
    ], "requests": [
        {"claim_id": "C", "revision": 1, "request_id": "original", "amount_cents": 10000, "status": "cancelled"}
    ], "admitted_event_ids": ["transfer"]}
    sheets = {"Finance activity": [
        {"Activity reference": "transfer", "Arrival batch": 4, "Activity type": "settled",
         "Request reference": "original", "Amount (EUR)": 100}
    ]}
    record_authorized_balances(snapshot, sheets)
    assert snapshot["claims"][0]["balance_cents"] == 10000
    assert snapshot["claims"][0]["paid_cents"] == 10000
    totals = handoff_totals(snapshot, sheets)
    assert totals["difference_cents"] == totals["paid_without_current_authority_cents"] == 10000


def test_operational_handoff_money_matches_retained_final_run():
    run = ROOT / "artifacts/runs/run-20261129-cancellation-resolution"
    snapshot = json.loads((run / "batches/batch-4.json").read_text())
    snapshot["operational_handoff"] = "case-actions-v1"
    totals = handoff_totals(snapshot, load_registers(run / "retained/registers.xlsx"))

    assert totals["payable_cents"] == 0
    assert totals["known_held_cents"] == 128001
    assert totals["unknown_claim_totals"] == 10
    assert totals["supported_within_unknown_cents"] == 6000
    assert totals["total_cash_cents"] == 1203415
    assert totals["reconciled_cash_cents"] == 1193415
    assert totals["unreconciled_cash_cents"] == 10000
    assert totals["outstanding_accepted_cents"] == 0
    assert totals["available_budget_cents"] == 296585


def test_operational_handoff_metrics_are_gated_and_known_zero_is_not_unknown():
    snapshot = {"claims": [{"claim_id": "C", "revision": 1, "status": "ready",
                            "allowed_cents": 0, "authorized_cents": 0, "lines": []}],
                "requests": [], "admitted_event_ids": [],
                "budget_review": [{"available_cents": 0}]}
    legacy = handoff_totals(snapshot, {})
    assert "payable_cents" not in legacy

    snapshot["operational_handoff"] = "case-actions-v1"
    current = handoff_totals(snapshot, {})
    assert current["payable_cents"] == current["available_budget_cents"] == 0
    assert current["unknown_claim_totals"] == 0


def test_operational_payable_and_unreconciled_cash_are_claim_scoped():
    snapshot = {
        "operational_handoff": "case-actions-v1",
        "balance_basis": "current-authorization",
        "claims": [
            {"claim_id": "underpaid", "revision": 1, "status": "ready",
             "allowed_cents": 1000, "authorized_cents": 1000},
            {"claim_id": "overpaid", "revision": 1, "status": "ready",
             "allowed_cents": 1000, "authorized_cents": 1000},
            {"claim_id": "old-cash", "revision": 2, "status": "ready",
             "allowed_cents": 1000, "authorized_cents": 1000},
            {"claim_id": "held", "revision": 1, "status": "held",
             "allowed_cents": 1000, "authorized_cents": 1000},
            {"claim_id": "explicit-unknown", "revision": 1, "status": "ready",
             "allowed_cents": 9000, "authorized_cents": None},
        ],
        "requests": [
            {"claim_id": "overpaid", "revision": 1, "request_id": "over",
             "amount_cents": 1500, "status": "accepted"},
            {"claim_id": "old-cash", "revision": 1, "request_id": "old",
             "amount_cents": 700, "status": "cancelled"},
            {"claim_id": "held", "revision": 1, "request_id": "held-request",
             "amount_cents": 1000, "status": "held"},
        ],
        "admitted_event_ids": ["over-event", "old-event", "held-partial"],
    }
    sheets = {"Finance activity": [
        {"Activity reference": "over-event", "Arrival batch": 1, "Activity type": "settled",
         "Request reference": "over", "Amount (EUR)": 15},
        {"Activity reference": "old-event", "Arrival batch": 1, "Activity type": "settled",
         "Request reference": "old", "Amount (EUR)": 7},
        {"Activity reference": "held-partial", "Arrival batch": 1, "Activity type": "settled",
         "Request reference": "held-request", "Amount (EUR)": 2},
    ]}

    totals = handoff_totals(snapshot, sheets)
    assert totals["payable_cents"] == 2000  # underpaid + old-cash; held and explicit-null excluded
    assert totals["total_cash_cents"] == 2400
    assert totals["reconciled_cash_cents"] == 1200  # Includes the partial payment with valid current authority.
    assert totals["unreconciled_cash_cents"] == 1200  # overpayment 500 + unbound old cash 700
