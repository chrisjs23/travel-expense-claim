import json
from datetime import datetime
from pathlib import Path

import pytest

from line_reply import fx_reply
from receipts import load_receipts
from workbook import load_registers


ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / "artifacts/runs/run-20261128-revision-review"


@pytest.fixture
def case():
    snapshot = json.loads((RUN / "batches/batch-2.json").read_text())
    items = json.loads((RUN / "repair-queue-batch-2.json").read_text())
    item = next(row for row in items if row.get("cost_id") == "COST-116-2")
    sheets = load_registers(RUN / "retained/registers.xlsx")
    receipts = load_receipts(RUN / "retained/receipts.pdf")
    payment = next(row for row in sheets["Merchant payments"]
                   if row["Expense reference"] == "COST-116-2")
    # Isolated fixture: make one exact, positive GBP rate on the employee paid date.
    sheets["FX"] = [{"Rate reference": "FX-GBP-2026-09-01",
                     "Rate date": datetime.combine(payment["Paid date"].date(), datetime.min.time()),
                     "Currency": "GBP", "EUR per currency unit": 1.17}]
    return snapshot, item, sheets, receipts


def test_exact_rate_verifies_only_the_matching_open_cost(case):
    snapshot, item, sheets, receipts = case
    assert fx_reply(snapshot, item, sheets, receipts) == {
        "item_id": item["item_id"], "subject_id": "C116", "revision": 1,
        "source_id": "registers", "event_id": "FX-GBP-2026-09-01",
        "cost_id": "COST-116-2", "verified": True,
    }
    cap_item = dict(item, cost_id="COST-116-1",
                    item_id="claim:C116:r1:line:COST-116-1:cap",
                    reason="Applicable cap or positive documented units missing",
                    missing_fact="Applicable cap or positive documented units missing")
    assert fx_reply(snapshot, cap_item, sheets, receipts) is None


@pytest.mark.parametrize("change", ["wrong_date", "wrong_currency", "duplicate", "invalid"])
def test_rate_must_be_unique_positive_finite_and_exact(case, change):
    snapshot, item, sheets, receipts = case
    rate = sheets["FX"][0]
    if change == "wrong_date":
        rate["Rate date"] = datetime(2026, 9, 2)
    elif change == "wrong_currency":
        rate["Currency"] = "USD"
    elif change == "duplicate":
        sheets["FX"].append(dict(rate))
    else:
        rate["EUR per currency unit"] = float("nan")
    assert fx_reply(snapshot, item, sheets, receipts) is None


def test_stale_revision_cannot_be_verified(case):
    snapshot, item, sheets, receipts = case
    item["revision"] = 2
    item["item_id"] = "claim:C116:r2:line:COST-116-2:fx"
    assert fx_reply(snapshot, item, sheets, receipts) is None


def test_one_verified_rate_advances_only_the_fx_step_in_the_case(case):
    from case_queue import advance_cases
    from full_delivery import _queue
    snapshot, item, sheets, receipts = case
    items = [s for s in _queue(snapshot, sheets, receipts) if s["subject_id"] == "C116"]
    original_sheets = dict(sheets, FX=[])
    prior, _ = advance_cases(snapshot, items, {}, original_sheets, [], receipts, {})
    assert prior["claim:C116"]["open_step_count"] == 2
    result, changes = advance_cases(snapshot, items, prior, sheets, [], receipts, {})
    c116 = result["claim:C116"]
    assert (c116["open_step_count"], c116["next_owner"]) == (1, "FIN-01")
    assert c116["next_step_id"] == "claim:C116:r1:line:COST-116-1:cap"
    done, = changes[0]["step_results"]
    assert done["item_id"] == item["item_id"] and done["evidence"][0]["reference"] == "FX-GBP-2026-09-01"
    assert advance_cases(snapshot, items, result, sheets, [], receipts, {}) == (result, [])
