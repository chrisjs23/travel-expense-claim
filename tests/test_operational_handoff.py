"""Cross-check the operator's sealed handoff against the actual delivered views and native evidence."""

import csv
import json
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

from pypdf import PdfReader

import trace
from claims_csv import FIELDS
from full_delivery import deliver
from receipts import load_receipts
from workbook import load_registers


ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / "artifacts/runs/run-20261129-operational-handoff"
DEMO = RUN.parent / "run-20261129-c116-fx-handoff"


def snapshot(run, batch):
    return json.loads((run / f"batches/batch-{batch}.json").read_bytes())


def test_all_held_claims_show_one_selected_owner_and_action_in_each_delivered_view(monkeypatch):
    final = snapshot(RUN, 4)
    outputs = deliver(RUN, write=False)
    assert all(path.read_bytes() == expected for path, expected in outputs.items())
    # Render and verify the common package once before opening each claim.
    monkeypatch.setattr(trace, "deliver", lambda run, write: outputs)
    queue = json.loads((RUN / "repair-queue-batch-4.json").read_bytes())
    cases = {case["subject_id"]: case for case in queue}
    with (RUN / "claims.csv").open(newline="") as stream:
        reader = csv.DictReader(stream)
        assert tuple(reader.fieldnames) == FIELDS
        rows = {row["claim_id"]: row for row in reader}
    report = (RUN / "report.md").read_text().split("## Unresolved work")[1].split("\n## ")[0]
    held = {c["claim_id"]: c for c in final["claims"] if c["status"] == "held"}
    assert len(rows) == 121 and len(queue) == len(held) == 14
    assert held.keys() == cases.keys()
    for cid, claim in held.items():
        case = cases[cid]
        assert case == final["repair_cases"][f"claim:{cid}"]
        selected, = [s for s in case["steps"] if s["item_id"] == claim["next_step_id"] and s["status"] == "open"]
        owner, action = selected["owner"], selected["next_action"]
        assert (owner, action) == (claim["next_owner"], claim["next_action"])
        assert rows[cid] == {k: "" if claim[k] is None else str(claim[k]) for k in FIELDS}
        assert rows[cid]["reason"].endswith(action)
        line, = [line for line in report.splitlines() if line.startswith(f"| {cid} r{claim['revision']} ")]
        assert f"| {owner} | {action} |" in line
        view = trace.current_claim(RUN, cid)
        assert (view["next_owner"], view["next_action"], view["steps"]) == (owner, action, case["steps"])
    assert cases["C08"]["next_owner"] == "EMP-01" and "merchant" in cases["C08"]["next_action"]
    assert cases["C18"]["next_owner"] == "FIN-01" and "F-C18-3" in cases["C18"]["next_action"]


def test_retained_expenses_and_finance_rows_reconcile_to_the_operational_report():
    retained = RUN / "retained"
    sheets = load_registers(retained / "registers.xlsx")
    receipts = load_receipts(retained / "receipts.pdf")
    binders = {name: PdfReader(retained / f"{name}.pdf") for name in ("initial-claims", "claim-updates")}
    # Claim binder pages identify the expense being claimed. Each figure has a
    # matching receipt and one settled merchant transaction for that employee.
    def supported(source, page, cid, cost):
        receipt = receipts[cost]
        submission = binders[source].pages[page - 1].extract_text()
        assert f"Claim reference: {cid}\n" in submission
        assert f"{cost} {receipt['receipt_id']}" in submission
        payment, = [row for row in sheets["Merchant payments"] if
                    (row["Employee ID"], row["Trip reference"], row["Expense reference"], row["Receipt reference"],
                     row["Currency"], row["Payment status"]) ==
                    (receipt["employee"], receipt["trip"], cost, receipt["receipt_id"], "EUR", "settled")]
        amount = Decimal(receipt["gross_amount"])
        assert Decimal(str(payment["Gross amount"])) == amount
        return amount

    known = {cid: supported(source, page, cid, cost) for source, page, cid, cost in (
        ("claim-updates", 4, "C18", "COST-18B"), ("initial-claims", 21, "C21", "COST-21"),
        ("initial-claims", 25, "C26", "COST-26"), ("initial-claims", 118, "C119", "COST-119-1"))}
    partial = {cid: supported("initial-claims", page, cid, cost) for page, cid, cost in (
        (113, "C114", "COST-114-1"), (116, "C117", "COST-117-2"))}
    assert sum(known.values()) == Decimal("1280.01") and sum(partial.values()) == 60
    final = snapshot(RUN, 4)
    assert {c["claim_id"]: c["allowed_cents"] for c in final["claims"]
            if c["status"] == "held" and c["allowed_cents"] is not None} == {k: v*100 for k, v in known.items()}
    unknown = {c["claim_id"]: c for c in final["claims"] if c["allowed_cents"] is None}
    assert set(unknown) == {"C08", "C10", "C22", "C23", "C25", "C112", "C113", "C114", "C116", "C117"}
    assert {cid: sum(l["allowed_cents"] or 0 for l in c["lines"]) for cid, c in unknown.items()
            if any(l["allowed_cents"] for l in c["lines"])} == {k: v*100 for k, v in partial.items()}

    events = {}
    for row in sorted(sheets["Finance activity"], key=lambda r: r["Arrival batch"]):
        events.setdefault(row["Activity reference"], row)
    net = defaultdict(Decimal)
    obligations = {}
    for ref, row in sorted(events.items(), key=lambda pair: pair[1]["Activity time (UTC)"]):
        rid, kind = row["Request reference"], row["Activity type"]
        if kind in ("accepted", "adjustment"):
            obligations[rid] = Decimal(str(row["Obligation (EUR)"]))
        elif kind == "cancelled":
            obligations.pop(rid)
        elif kind in ("settled", "refund"):
            if kind == "refund":
                original = events[row["Original activity reference"]]
                assert (original["Activity type"], original["Request reference"]) == ("settled", rid)
            net[rid] += Decimal(str(row["Amount (EUR)"])) * (1 if kind == "settled" else -1)
    assert all(net[rid] == amount for rid, amount in obligations.items())
    assert net.keys() - obligations.keys() == {"REQ-C18"}
    assert events["F-C18-3"]["Request reference"] == "REQ-C18"
    assert net["REQ-C18"] == 100 and sum(net.values()) == Decimal("12034.15")
    assert sum(obligations.values()) == Decimal("11934.15")
    ledger = sheets["Budget"]
    available = sum(Decimal(str(row["Allocation or commitment (EUR)"]))
                    * (1 if row["Entry type"] == "allocation" else -1) for row in ledger) - sum(net.values())
    assert available == Decimal("2965.85")
    report = (RUN / "report.md").read_text()
    for label, value in (("Payable authorized balances", 0), ("Known held entitlement", sum(known.values())),
                         ("Supported lines within unknown claim totals", sum(partial.values())),
                         ("Total confirmed net cash", sum(net.values())),
                         ("Cash reconciled to current authorization", sum(obligations.values())),
                         ("Unreconciled confirmed cash", net["REQ-C18"]), ("Outstanding accepted commitments", 0),
                         ("Available budget", available)):
        assert f"| {label} | {value:,.2f} |" in report
    assert "10 claims have unknown totals." in report


def test_fixture_reopens_c116_and_closes_only_the_exact_fx_fact():
    before, after = (snapshot(DEMO, b) for b in (4, 5))
    previous = before["repair_cases"]["claim:C116"]
    case = after["repair_cases"]["claim:C116"]
    assert {s["item_id"].rsplit(":", 1)[-1] for s in previous["steps"] if s["status"] == "open"} == {"cap", "fx"}
    fx, = [s for s in case["steps"] if s["status"] == "completed"]
    assert fx["cost_id"] == "COST-116-2"
    assert fx["evidence"][0]["delivery_sha256"] == after["fx_delivery"]["sha256"]
    assert (DEMO / after["fx_delivery"]["path"]).read_bytes() == (ROOT / "tests/fixtures/c116-demo-fx.json").read_bytes()
    view = trace.current_claim(DEMO, "C116")
    assert view["uses_test_evidence"] and view["next_owner"] == "FIN-01" and "cap" in view["next_action"]
    assert case["open_step_count"] == 1 and case["next_step_id"].endswith("COST-116-1:cap")
    assert [line["allowed_cents"] for line in view["claim"]["lines"]] == [None, 1170]
    assert (view["claim"]["status"], view["claim"]["allowed_cents"], view["claim"]["authorized_cents"]) == (
        "held", None, None)


def test_settlement_and_cancellation_dispositions_have_separate_provenance():
    second, third, final = (snapshot(RUN, b)["repair_cases"] for b in (2, 3, 4))
    assert second["claim:C17"]["open_step_count"] == 1
    assert third["claim:C17"]["status"] == "closed"
    assert third["claim:C121"]["open_step_count"] == 1
    action = third["claim:C121"]["next_step_id"]
    assert third["claim:C121"]["next_owner"] == "FIN-01" and "REQ-C121" in action
    proof, = [s for s in final["claim:C121"]["steps"] if s["item_id"] == action]
    assert (proof["opened_in"], proof["ended_in"], proof["status"]) == ("batch-3", "batch-4", "completed")
    assert [e["reference"] for e in proof["evidence"]] == ["F-C121-1"]
    active = [s for s in final["claim:C18"]["steps"] if s["status"] == "open"]
    late, = [s for s in active if s.get("late_transfer_ids")]
    assert (late["request_id"], late["revision"], late["late_transfer_ids"]) == ("REQ-C18", 1, ["F-C18-3"])
    assert not any(s.get("finance_action") == "settlement" for s in active)
    assert {s["required_role"] for s in active if s.get("required_role") and s["revision"] == 2} == {
        "administration", "budget_owner", "supervisor"}
