from datetime import date
from decimal import Decimal
from pathlib import Path

from updates import read_updates


ROOT = Path(__file__).resolve().parents[1]
PDF = ROOT / "artifacts/runs/run-20261127-stage6-final-replay/retained/claim-updates.pdf"


def test_retained_updates_pages_and_batches():
    rows = read_updates(PDF)
    assert len(rows) == 7
    assert [row["page_number"] for row in rows] == list(range(1, 8))
    assert [row["arrival_batch"] for row in rows] == [3, 3, 3, 3, 3, 3, 4]
    assert rows[0]["submitted_date"] == date(2026, 9, 1)
    assert rows[0]["lines"][0]["original_amount"] == Decimal("80.00")


def test_same_claim_revisions_are_separate_source_records():
    rows = read_updates(PDF)
    c19 = [row for row in rows if row["claim_id"] == "C19"]
    assert [(row["revision"], row["arrival_batch"]) for row in c19] == [(2, 3), (3, 4)]
    assert c19[0]["lines"][0]["cost_id"] == c19[1]["lines"][0]["cost_id"] == "COST-19"
    assert c19[0]["finance_exception"]["allowed_original_amount"] == Decimal("80.00")
    assert c19[1]["finance_exception"]["cancellation_id"] == "TC019"


def test_linked_claim_lines_and_cancellation_exception_are_preserved():
    rows = read_updates(PDF)
    c24 = next(row for row in rows if row["claim_id"] == "C24")
    assert c24["related_earlier_claims"] == ["C03"]
    assert [line["cost_id"] for line in c24["lines"]] == ["COST-03", "COST-24"]
    c121 = next(row for row in rows if row["claim_id"] == "C121")
    exception = c121["finance_exception"]
    assert exception["claim_id"] == "C121"
    assert exception["revision"] == 2
    assert exception["cost_id"] == "COST-121"
    assert exception["allowed_original_amount"] == Decimal("20.00")
    assert exception["covered_issues"] == "Travel cancellation"
    assert exception["cancellation_id"] == "TC121"
    assert "non-refundable business cost" in exception["reason"]
