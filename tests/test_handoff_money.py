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
