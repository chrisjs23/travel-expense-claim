"""Explain individual queue transitions using the sources admitted by this batch."""

from datetime import datetime
from decimal import Decimal

from handoff_money import _request_payments
from line_reply import fx_reply
from repair_queue import cost_basis, review_evidence_validator
from revision_review import cancellation_costs_covered
import eligibility


def _finance_result(step, snapshot, sheets, process):
    rid, action = step["request_id"], step["finance_action"]
    req = next((r for r in snapshot["requests"] if r["request_id"] == rid), None)
    if not req or req["claim_id"] != step["subject_id"]:
        return None
    if step.get("cancellation_id") and (not process or rid not in process["original_request_ids"]):
        return None
    batch = int(snapshot["batch_id"].split("-")[1])
    admitted = set(snapshot["admitted_event_ids"])
    events = {}
    for row in sorted(sheets["Finance activity"], key=lambda r: r["Arrival batch"]):
        key = row["Activity reference"]
        if key in admitted and row["Arrival batch"] <= batch and row["Request reference"] == rid:
            events.setdefault(key, row)
    matches = [r for r in events.values() if r["Activity type"] == action
               and r["Claim reference"] == req["claim_id"] and r["Payee ID"] == req["payee"]
               and r["Currency"] == req["currency"] and r["Finance officer"] == step["owner"]]
    if action in ("retry_authorized", "cancelled"):
        original = events.get(step["origin_event_id"])
        expected = "failed" if action == "retry_authorized" else "cancellation_requested"
        if not original or original["Activity type"] != expected:
            return None
        matches = [r for r in matches if r["Activity time (UTC)"] > original["Activity time (UTC)"]]
    elif action == "resolution" and step.get("late_transfer_ids"):
        dispositions = {d["event_id"]: d["disposition_event_id"] for d in req.get("finance_dispositions", [])}
        required = set(step["late_transfer_ids"])
        matches = [r for r in matches if r["Original activity reference"] in required
                   and dispositions.get(r["Original activity reference"]) == r["Activity reference"]
                   and (original := events.get(r["Original activity reference"]))
                   and original["Activity type"] == "settled"
                   and original["Activity time (UTC)"] < r["Activity time (UTC)"]]
        if {r["Original activity reference"] for r in matches} != required:
            return None
    elif action == "resolution":
        claim = next(c for c in snapshot["claims"] if c["claim_id"] == req["claim_id"])
        if req.get("resolution_revision") != claim["revision"]:
            return None
        if process and (process["trip_id"], process["trip_revision"]) != (claim["trip_id"], claim["trip_revision"]):
            return None
        matches = [r for r in matches if r["Activity reference"] == req.get("resolution_event_id")]
    elif action == "refund":
        if _request_payments(snapshot, sheets).get(rid, 0) != req["amount_cents"]:
            return None
        matches = [r for r in matches if (settled := events.get(r["Original activity reference"]))
                   and settled["Activity type"] == "settled" and settled["Activity time (UTC)"] < r["Activity time (UTC)"]]
        basis = step["refund_basis"]
        matches = [r for r in matches if r["Original activity reference"] in basis["transfer_ids"]
                   and r["Activity reference"] not in basis["previous_refunds"]]
        if sum(Decimal(str(r["Amount (EUR)"])) * 100 for r in matches) < basis["excess_cents"]:
            return None
    else:
        return None
    if not matches:
        return None
    evidence = []
    for r in matches:
        entry = dict(source_id="registers", reference=r["Activity reference"], request_id=rid,
                     activity_type=action, actor=r["Finance officer"])
        if action == "refund" or step.get("late_transfer_ids"):
            entry["original_transfer"] = r["Original activity reference"]
        if step.get("origin_event_id"):
            entry["original_event"] = step["origin_event_id"]
        evidence.append(entry)
    return dict(status="completed", evidence=evidence, actor=step["owner"])


def _cost_result(snapshot, process, updates, sheets):
    if not process or process["status"] != "confirmed" or not process["affected_claim_ids"]:
        return None
    evidence = []
    for cid in process["affected_claim_ids"]:
        claim = next((c for c in snapshot["claims"] if c["claim_id"] == cid), None)
        if not claim or (claim["trip_id"], claim["trip_revision"]) != (process["trip_id"], process["trip_revision"]):
            return None
        if not cancellation_costs_covered(claim, process["cancellation_id"]):
            return None
        exception = claim["finance_exception"]
        update = next((u for u in updates if u["claim_id"] == cid and u["revision"] == claim["revision"]
                       and u["page_number"] == exception["source_page"] and u["trip_id"] == claim["trip_id"]
                       and u["trip_revision"] == claim["trip_revision"]
                       and u["arrival_batch"] <= int(snapshot["batch_id"].split("-")[1])), None)
        raw = (update or {}).get("finance_exception") or {}
        if not raw or not any(p["Employee ID"] == update["employee_id"] and p["Finance officer"] == exception["officer"]
                              for p in sheets["People"]):
            return None
        if (raw["claim_id"] != cid or raw["revision"] != claim["revision"] or raw["cost_id"] != exception["cost_id"]
                or raw["cancellation_id"] != process["cancellation_id"] or raw["authorizing_officer"] != exception["officer"]
                or raw["reason"] != exception["reason"] or raw["covered_issues"] != exception["covered_issues"]
                or raw["cost_id"] not in {line["cost_id"] for line in update["lines"]} or raw["allowed_original_amount"] is None
                or raw["allowed_original_amount"] * 100 != exception["allowed_original_cents"]):
            return None
        evidence.append(dict(source_id="claim-updates", reference=f"page-{update['page_number']}", claim_id=cid,
                             revision=claim["revision"], cost_id=raw["cost_id"], cancellation_id=raw["cancellation_id"],
                             actor=exception["officer"], allowed_original_cents=exception["allowed_original_cents"]))
    return dict(status="completed", evidence=evidence)


def _settlement_result(step, snapshot, sheets, process):
    if snapshot.get("operational_handoff") != "case-actions-v1":
        return None
    request = next((r for r in snapshot.get("requests", [])
                    if r["request_id"] == step.get("request_id")), None)
    finance = next((f for f in (process or {}).get("request_finances", [])
                    if f.get("request_id") == step.get("request_id")), None)
    if (not request or not finance or request["status"] != "settled"
            or finance["acceptance_id"] != step["acceptance_id"] or finance["revision"] != step["revision"]
            or finance["claim_id"] != step["subject_id"] or finance["net_paid_cents"] != finance["obligation_cents"]):
        return None
    # request_finances contains the original, admitted event IDs for this exact request.
    ids = set(finance["transfer_ids"] + finance["refund_ids"])
    if not ids or not ids <= set(snapshot["admitted_event_ids"]):
        return None
    events = {}
    for row in sorted(sheets["Finance activity"], key=lambda r: r["Arrival batch"]):
        ref = row["Activity reference"]
        if ref in ids:
            events.setdefault(ref, row)
    if events.keys() != ids:
        return None
    net = 0
    evidence = []
    for ref, row in events.items():
        if (row["Request reference"], row["Claim reference"], row["Payee ID"], row["Currency"],
                row["Finance officer"]) != (request["request_id"], request["claim_id"], request["payee"],
                                             request["currency"], step["owner"]):
            return None
        amount = int(Decimal(str(row["Amount (EUR)"])) * 100)
        if ref in finance["refund_ids"]:
            if row["Activity type"] != "refund" or row["Original activity reference"] not in finance["transfer_ids"]:
                return None
            amount = -amount
        elif row["Activity type"] != "settled":
            return None
        net += amount
        evidence.append(dict(source_id="registers", reference=ref, request_id=request["request_id"],
                             claim_id=request["claim_id"], amount_cents=amount))
    if net == finance["obligation_cents"]:
        return dict(status="completed", evidence=evidence)
    return None


def _line_result(step, claim, line, snapshot, sheets, updates, receipts):
    kind = step["item_id"].rsplit(":", 1)[-1]
    cost = step["cost_id"]
    if kind == "fx":
        # A still-identical expense may now belong to a later reviewed revision.
        current = dict(step, revision=claim["revision"],
                       item_id=f"claim:{claim['claim_id']}:r{claim['revision']}:line:{cost}:fx")
        return _fx_result(snapshot, current, sheets, receipts)
    if kind in ("receipt", "merchant", "cap"):
        proof = eligibility.line_proof(claim, line, sheets, receipts)
        if kind == "receipt" and proof["receipt"]:
            return dict(status="completed", evidence=[dict(source_id="receipts", reference=proof["receipt_id"],
                        page=proof["receipt_page"], cost_id=cost)])
        if kind == "merchant" and proof["merchant"]:
            return dict(status="completed", evidence=[dict(source_id="registers", reference=transaction,
                        cost_id=cost, paid_date=proof["paid_date"]) for transaction in proof["merchant_transaction_ids"]])
        if kind == "cap" and proof["receipt"] and proof["merchant"]:
            receipt = receipts[cost]
            trip = next(t for t in sheets["Trips"] if (t["Trip reference"], t["Trip revision"]) ==
                        (claim["trip_id"], claim["trip_revision"]))
            _, reference = eligibility.category_amount(Decimal(line["claimed_amount"]), line["currency"],
                receipt["category"], receipt, trip, datetime.fromisoformat(proof["paid_date"]), sheets["Caps"], [])
            if reference and reference == line.get("cap_reference"):
                return dict(status="completed", evidence=[dict(source_id="registers", reference=reference,
                            cost_id=cost, paid_date=proof["paid_date"])])
        return None
    exception = line.get("exception_evidence") or {}
    if kind == "permit":
        permit = snapshot.get("permit_reviews", {}).get(claim["trip_id"], {})
        if (permit.get("permit_id") == step["permit_id"] and permit.get("trip_revision") == claim["trip_revision"]
                and not permit["finding"] and permit["decision_ids"]):
            return dict(status="completed", evidence=[dict(source_id="registers", reference=ref,
                        permit_id=step["permit_id"], cost_id=cost) for ref in permit["decision_ids"]])
    finding = {"late-filing": "late_filing", "category": "unknown_category", "permit": step.get("permit_finding"),
               "cancellation": "travel_cancellation"}.get(kind)
    if finding and finding in exception.get("resolved_findings", []):
        update = next((u for u in updates if u["claim_id"] == claim["claim_id"] and u["revision"] == claim["revision"]
                      and u["page_number"] == exception["page"] and u["finance_exception"]
                      and u["arrival_batch"] <= int(snapshot["batch_id"].split("-")[1])), None)
        raw = (update or {}).get("finance_exception") or {}
        if (raw.get("cost_id") == cost and raw.get("authorizing_officer") == exception["actor"]
                and finding in eligibility.covered_issues(raw)
                and raw.get("cancellation_id") == exception.get("cancellation_id")
                and (kind != "cancellation" or exception.get("cancellation_id") == step["cost_cancellation_id"])):
            ev = dict(source_id="claim-updates", reference=f"page-{update['page_number']}", claim_id=claim["claim_id"],
                      revision=claim["revision"], cost_id=cost, actor=exception["actor"], finding=finding)
            if exception.get("cancellation_id"):
                ev["cancellation_id"] = exception["cancellation_id"]
            return dict(status="completed", evidence=[ev])
    return None


def _fx_result(snapshot, step, sheets, receipts):
    reply = fx_reply(snapshot, step, sheets, receipts)
    if reply:
        evidence = dict(source_id="fx-delivery" if reply.get("delivery_sha256") else reply["source_id"],
                        reference=reply["event_id"], cost_id=reply["cost_id"])
        if reply.get("delivery_sha256"):
            evidence["delivery_sha256"] = reply["delivery_sha256"]
        return dict(status="completed", evidence=[evidence])
    return None


def step_result(step, snapshot, sheets, updates, receipts, confirmations):
    key = step["item_id"]
    if step["run_id"] != snapshot["run_id"]:
        return None
    process = next((c for c in snapshot["travel_cancellations"]
                    if c["cancellation_id"] == step.get("cancellation_id")), None)
    if step.get("deferred_event_id"):
        if (process and process["status"] == "confirmed"
                and {step["deferred_event_id"], step["expected_initiation"]} <= set(process["admitted_cancellation_event_ids"])):
            return dict(status="completed", evidence=[dict(source_id="registers", reference=step["deferred_event_id"],
                        initiation=step["expected_initiation"], cancellation_id=process["cancellation_id"])])
        return None
    if step.get("finance_action"):
        if step["finance_action"] == "settlement":
            return _settlement_result(step, snapshot, sheets, process)
        return _finance_result(step, snapshot, sheets, process)
    if step.get("request_id"):
        return None  # An outstanding transfer disposition survives a claim revision.
    if "initiation_id" in step:
        response = confirmations.get(key)
        if response and response["status"] == "closed" and process and response["cancellation_id"] == process["cancellation_id"]:
            return dict(status="completed", evidence=[dict(source_id="registers", reference=response["event_id"],
                        initiation=step["initiation_id"], actor=step["owner"])])
        return None
    if process and key.startswith("cancellation:") and key.endswith("-costs"):
        return _cost_result(snapshot, process, updates, sheets)
    claim = next((c for c in snapshot["claims"] if c["claim_id"] == step["subject_id"]), None)
    if not claim or step["subject_type"] != "claim":
        return None
    if step.get("cost_id") and snapshot.get("operational_handoff") == "case-actions-v1":
        line = next((l for l in claim["lines"] if l["cost_id"] == step["cost_id"]), None)
        if line and (claim["revision"] == step["revision"] or step.get("cost_basis") == cost_basis(claim, line)):
            return _line_result(step, claim, line, snapshot, sheets, updates, receipts)
    if claim["revision"] > step["revision"]:
        update = next((u for u in updates if u["claim_id"] == claim["claim_id"] and u["revision"] == claim["revision"]
                       and u["arrival_batch"] <= int(snapshot["batch_id"].split("-")[1])
                       and u["page_number"] == (claim.get("update_source") or {}).get("page")), None)
        if update:
            evidence = dict(source_id="claim-updates", reference=f"page-{update['page_number']}",
                            claim_id=claim["claim_id"], revision=claim["revision"])
            if snapshot.get("operational_handoff") == "case-actions-v1" and step.get("cost_id"):
                evidence.update(cost_id=step["cost_id"], prior_revision=step["revision"])
            return dict(status="superseded", evidence=[evidence])
        return None
    role = step.get("required_role")
    if key.endswith(":recheck") and claim["status"] != "held" and all(
            line["status"] != "unresolved" for line in claim["lines"]):
        return dict(status="completed", evidence=[dict(reference=f"batches/{snapshot['batch_id']}.json",
                    claim_id=claim["claim_id"], revision=claim["revision"], status=claim["status"])])
    if role and not step.get("decision_id") and role not in claim.get("missing_review_roles", []):
        validate = review_evidence_validator(snapshot, sheets)
        for decision_id in claim["decision_ids"]:
            if validate(dict(role=role, decision_id=decision_id), step):
                return dict(status="completed", evidence=[dict(source_id="registers", reference=decision_id,
                            revision=claim["revision"], role=role, actor=step["owner"])])
    return _fx_result(snapshot, step, sheets, receipts)
