from datetime import datetime

from revision_review import cancellation_costs_covered, record_cancellation_findings


def _case(*, payment_date, paid_day="2026-11-14", confirmed_at="2026-11-14T12:00:00Z",
          exception=None, marker="request-bound"):
    line = dict(cost_id="COST-1", status="supported", allowed_cents=9000,
                policy_amount_cents=9000, paid_date=paid_day,
                merchant_transaction_ids=["M-1"], findings=[])
    claim = dict(claim_id="C1", revision=2, trip_id="T1", trip_revision=1,
                 paid_cents=1000, allowed_cents=9000, balance_cents=8000,
                 authorized_cents=9000, lines=[line])
    if exception:
        claim["finance_exception"] = exception
        line["exception_evidence"] = dict(claim_id="C1", revision=2, cost_id="COST-1",
            actor="FIN-1", cancellation_id="TC1", resolved_findings=["travel_cancellation"])
    snapshot = dict(cancellation_reconciliation=marker, claims=[claim], travel_cancellations=[dict(
        cancellation_id="TC1", status="confirmed", trip_id="T1", trip_revision=1,
        confirmed_at=confirmed_at, admitted_cancellation_event_ids=["EV1"])])
    sheets = dict(Trips=[{"Trip reference": "T1", "Employee ID": "EMP1"}],
        People=[{"Employee ID": "EMP1", "Finance officer": "FIN-1", "Supervisor": "SUP-1"}],
        **{"Merchant payments": [dict(**{"Employee ID": "EMP1", "Trip reference": "T1",
            "Expense reference": "COST-1", "Payment status": "settled", "Paid date": payment_date,
            "Transaction reference": "M-1"})]})
    return snapshot, sheets, claim, line


def _exception(*, covered="travel_cancellation"):
    return dict(cost_id="COST-1", cancellation_id="TC1", source_page=12, officer="FIN-1",
                reason="Disposition", covered_issues=covered)


def test_request_bound_cancellation_without_exact_disposition_withholds_line_amount():
    snapshot, sheets, claim, line = _case(payment_date=datetime(2026, 11, 13, 9), paid_day="2026-11-13")

    record_cancellation_findings(snapshot, sheets, "Europe/Amsterdam")

    assert line["policy_amount_cents"] == 9000
    assert line["paid_date"] == "2026-11-13"
    assert line["merchant_transaction_ids"] == ["M-1"]
    assert line["allowed_cents"] is None and line["owner"] == "FIN-1"
    assert line["cancellation_findings"]["TC1"]["finding"] == "travel_cancellation"
    assert line["cancellation_findings"]["TC1"]["disposition_page"] is None
    assert (claim["allowed_cents"], claim["balance_cents"], claim["authorized_cents"]) == (None, None, None)
    record_cancellation_findings(snapshot, sheets, "Europe/Amsterdam")
    assert line["cancellation_findings"]["TC1"]["reviewed_before_hold_cents"] == 9000


def test_request_bound_empty_transaction_ids_do_not_fall_back_to_cost_only_payment():
    snapshot, sheets, claim, line = _case(payment_date=datetime(2026, 11, 13, 9), paid_day="2026-11-13")
    line["merchant_transaction_ids"] = []

    record_cancellation_findings(snapshot, sheets, "Europe/Amsterdam")

    assert "cancellation_findings" not in line
    assert line["allowed_cents"] == 9000 and claim["allowed_cents"] == 9000


def test_request_bound_same_day_date_only_payment_records_unknown_order():
    snapshot, sheets, claim, line = _case(payment_date=None)
    sheets["Merchant payments"][0]["Paid date"] = None

    record_cancellation_findings(snapshot, sheets, "Europe/Amsterdam")

    finding = line["cancellation_findings"]["TC1"]
    assert finding["payment_order"] == "unknown"
    assert finding["owner"] == "FIN-1"
    assert line["allowed_cents"] is None and claim["allowed_cents"] is None


def test_excluded_line_is_not_reopened_by_cancellation():
    snapshot, sheets, claim, line = _case(payment_date=datetime(2026, 11, 13, 9), paid_day="2026-11-13")
    line.update(status="excluded", allowed_cents=0)
    claim.update(allowed_cents=0, balance_cents=-1000)
    sheets.pop("People")

    record_cancellation_findings(snapshot, sheets, "Europe/Amsterdam")

    assert "cancellation_findings" not in line
    assert line["allowed_cents"] == 0 and claim["allowed_cents"] == 0


def test_request_bound_payment_after_confirmation_is_held_even_with_disposition():
    exception = _exception()
    snapshot, sheets, claim, line = _case(payment_date=datetime(2026, 11, 15, 9), paid_day="2026-11-15",
                                          exception=exception)

    record_cancellation_findings(snapshot, sheets, "Europe/Amsterdam")

    finding = line["cancellation_findings"]["TC1"]
    assert finding["payment_order"] == "after_confirmation"
    assert finding["hold_reason"] == "Payment occurred after travel cancellation confirmation"
    assert line["allowed_cents"] is None and claim["allowed_cents"] is None


def test_request_bound_exact_disposition_preserves_entitlement_and_coverage():
    exception = _exception()
    snapshot, sheets, claim, line = _case(payment_date=datetime(2026, 11, 13, 9), paid_day="2026-11-13",
                                          exception=exception)

    record_cancellation_findings(snapshot, sheets, "Europe/Amsterdam")

    assert line["allowed_cents"] == 9000
    assert claim["allowed_cents"] == 9000 and claim["balance_cents"] == 8000
    assert line["cancellation_findings"]["TC1"]["disposition_page"] == 12
    assert cancellation_costs_covered(claim, "TC1", request_bound=True)


def test_request_bound_cancellation_coverage_requires_matching_actor_evidence():
    exception = _exception()
    snapshot, sheets, claim, line = _case(payment_date=datetime(2026, 11, 14, 9), exception=exception)
    line["exception_evidence"]["actor"] = "FIN-2"

    assert not cancellation_costs_covered(claim, "TC1", request_bound=True)


def test_legacy_cancellation_findings_keep_existing_shape():
    snapshot, sheets, claim, line = _case(payment_date=datetime(2026, 11, 14, 9), paid_day="2026-11-14",
                                          confirmed_at="2026-11-15T12:00:00Z", marker=None)
    snapshot.pop("cancellation_reconciliation")

    record_cancellation_findings(snapshot, sheets, "Europe/Amsterdam")

    finding = line["cancellation_findings"]["TC1"]
    assert set(finding) == {"finding", "trip_revision", "confirmation_event_id", "merchant_payment_id", "disposition_page"}
    assert line["allowed_cents"] == 9000 and claim["allowed_cents"] == 9000
