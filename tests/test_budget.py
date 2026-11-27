from budget import budget_review


def inputs(requests=(), events=(), admitted=()):
    person = {
        "Employee ID": "EMP-1", "Department": "Consulting",
        "Project": "Client-A", "Budget period": 2026,
    }
    trip = {"Trip reference": "T1", "Employee ID": "EMP-1"}
    packets = [{"Decision reference": decision, "Trip reference": "T1",
                "Employee ID": "EMP-1"}
               for request in requests for decision in request["decision_ids"]]
    budget = [
        {"Ledger reference": "ALLOC", "Department": "Consulting", "Project": "Client-A",
         "Budget period": 2026, "Entry type": "allocation",
         "Allocation or commitment (EUR)": 20000, "Settled (EUR)": 0, "Refunded (EUR)": 0},
        {"Ledger reference": "OLD", "Department": "Consulting", "Project": "Client-A",
         "Budget period": 2026, "Entry type": "obligation",
         "Allocation or commitment (EUR)": 3000, "Settled (EUR)": 2000, "Refunded (EUR)": 500},
    ]
    finance = [dict({"Activity reference": event_id}, **event)
               for event_id, event in events]
    return ({"requests": list(requests), "admitted_event_ids": list(admitted)},
            {"People": [person], "Trips": [trip], "Review packets": packets,
             "Budget": budget, "Finance activity": finance})


def test_existing_obligation_counts_settled_and_remaining_once():
    snapshot, sheets = inputs()
    result = budget_review(snapshot, sheets)[0]
    assert result["allocation_cents"] == 2_000_000
    assert result["net_settled_cents"] == 150_000
    assert result["remaining_commitments_cents"] == 100_000
    assert result["available_cents"] == 1_750_000


def test_accepted_request_and_refund_reduce_remaining_commitment_without_double_count():
    request = {"request_id": "REQ-1", "claim_id": "C1", "revision": 1,
               "amount_cents": 100_000, "status": "settled", "decision_ids": ["D1"]}
    events = [
        ("F1", {"Request reference": "REQ-1", "Activity type": "settled", "Amount (EUR)": 600}),
        ("F2", {"Request reference": "REQ-1", "Activity type": "refund", "Amount (EUR)": 100}),
    ]
    snapshot, sheets = inputs([request], events, ["F1", "F2"])
    result = budget_review(snapshot, sheets)[0]
    assert result["net_settled_cents"] == 200_000
    assert result["remaining_commitments_cents"] == 150_000
    assert result["available_cents"] == 1_650_000
    assert result["request_ids"] == ["REQ-1"]


def test_cancelled_request_releases_unpaid_commitment_but_keeps_transfer():
    request = {"request_id": "REQ-1", "claim_id": "C1", "revision": 1,
               "amount_cents": 100_000, "status": "cancelled", "decision_ids": ["D1"]}
    events = [("F1", {"Request reference": "REQ-1", "Activity type": "settled",
                      "Amount (EUR)": 250})]
    snapshot, sheets = inputs([request], events, ["F1"])
    result = budget_review(snapshot, sheets)[0]
    assert result["net_settled_cents"] == 175_000
    assert result["remaining_commitments_cents"] == 100_000
    assert result["request_ids"] == []
