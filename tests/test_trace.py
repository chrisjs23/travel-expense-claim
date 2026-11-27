import importlib.util
import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / "artifacts/runs/run-20261127-stage2-verified"
sys.path.insert(0, str(ROOT / "skills/travel-expense-claim"))
SPEC = importlib.util.spec_from_file_location(
    "trace", ROOT / "skills/travel-expense-claim/trace.py")
trace = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(trace)


def test_c01_ordinary_path_is_connected_to_retained_sources():
    result = trace.trace_claim(RUN, "C01")
    assert result["claim"]["status"] == "ready"
    assert result["claim"]["allowed_cents"] == 10000
    assert result["trip"]["Trip reference"] == "T01"
    assert result["employee"]["Employee ID"] == "EMP-01"
    assert result["lines"][0]["receipt"]["receipt_id"] == "R-COST-01"
    assert result["lines"][0]["merchant_payment"]["Payment status"] == "settled"
    assert {item["ledger"]["Review roles"] for item in result["decisions"]} == {
        "administration", "budget_owner", "supervisor"}
    assert result["request"]["request_id"] == "REQ-C01"
    assert result["request"]["amount_cents"] == 10000
    assert [item["Activity reference"] for item in result["finance_events"]] == [
        "F-C01-accepted"]
    assert result["claim"]["paid_cents"] == 0
    assert result["claim"]["balance_cents"] == 10000
    assert json.loads((RUN / "ordinary-path-C01.json").read_text())["claim"]["claim_id"] == "C01"


def test_c02_international_path_includes_permit_authority():
    result = trace.trace_claim(RUN, "C02")
    assert result["trip"]["Permit reference"] == "P02"
    assert {item["ledger"]["Review roles"] for item in result["permit_decisions"]} == {
        "administration", "budget_owner", "supervisor", "director"}
    assert result["claim"]["allowed_cents"] == 54000
    assert result["request"]["amount_cents"] == 54000
