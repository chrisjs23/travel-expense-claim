"""Keep related repair actions together while preserving each action's evidence."""

from collections import defaultdict

from handoff_money import _request_payments
from step_proof import step_result


def _priority(step):
    key = step["item_id"]
    if "initiation_id" in step:
        rank = 0
    elif step.get("required_role") and not step.get("decision_id"):
        rank = {"administration": 4, "budget_owner": 5, "supervisor": 5, "director": 6}[step["required_role"]]
    elif step.get("finance_action") == "resolution":
        rank = 3
    elif step.get("finance_action") == "refund":
        rank = 2
    else:
        rank = 1
    return rank, key


def _actions(snapshot, items, sheets):
    claims = {c["claim_id"]: c for c in snapshot["claims"]}
    processes = {c["cancellation_id"]: c for c in snapshot["travel_cancellations"]}
    requests = {r["request_id"]: r for r in snapshot["requests"]}
    paid = _request_payments(snapshot, sheets)
    admitted = {}
    ids = set(snapshot["admitted_event_ids"])
    batch_number = int(snapshot["batch_id"].split("-")[1])
    for r in sorted(sheets["Finance activity"], key=lambda row: row["Arrival batch"]):
        if r["Activity reference"] in ids and r["Arrival batch"] <= batch_number:
            admitted.setdefault(r["Activity reference"], r)
    late_by_request = defaultdict(list)
    if "intake_workpaper" in snapshot:
        for event in admitted.values():
            rid = event["Request reference"]
            if event["Activity type"] == "settled" and any(
                    other["Request reference"] == rid and other["Activity type"] == "cancelled"
                    and other["Activity time (UTC)"] < event["Activity time (UTC)"] for other in admitted.values()):
                late_by_request[rid].append(event["Activity reference"])
    cancellation_rows = {r["Cancellation activity reference"]: r for r in sheets["Travel cancellations"]
                         if r["Arrival batch"] <= batch_number} if "intake_workpaper" in snapshot else {}
    grouped = defaultdict(list)
    for item in items:
        step = dict(item)
        key = step["item_id"]
        cid = step["subject_id"] if step["subject_type"] == "claim" else None
        process = None
        if key.startswith("cancellation:"):
            process = processes[key.split(":")[1]]
            step["cancellation_id"] = process["cancellation_id"]
            if len(process["affected_claim_ids"]) == 1:
                cid, = process["affected_claim_ids"]
        case_id = f"claim:{cid}" if cid else ":".join(key.split(":")[:2])
        deferred = cancellation_rows.get(step.get("issue_record_id"))
        if deferred and deferred["Action"] == "confirmed":
            step.update(cancellation_id=deferred["Cancellation reference"],
                        deferred_event_id=deferred["Cancellation activity reference"],
                        expected_initiation=deferred["Initiation activity reference"])
            linked = [c["claim_id"] for c in claims.values() if (c["trip_id"], c["trip_revision"]) ==
                      (deferred["Trip reference"], deferred["Trip revision"])]
            case_id = f"claim:{linked[0]}" if len(linked) == 1 else f"cancellation:{step['cancellation_id']}"
        grouped[case_id].append(step)
        if process and "initiation_id" not in step:
            owner = next(p["Finance officer"] for t in sheets["Trips"] if t["Trip reference"] == process["trip_id"]
                         for p in sheets["People"] if p["Employee ID"] == t["Employee ID"])
            step.update(expected_source_ids=["claim-updates"], missing_fact="Finance disposition for affected costs",
                        owner=owner, next_action=f"Provide a cost disposition for {process['cancellation_id']}")
        elif key.startswith("issue:finance-"):
            # The canonical issue ID survives additional links to a claim-level hold.
            step["issue_record_id"] = key.removeprefix("issue:")
            trigger = admitted.get(key.removeprefix("issue:finance-"))
            if trigger and trigger["Activity type"] in ("failed", "cancellation_requested"):
                step.update(request_id=trigger["Request reference"], origin_event_id=trigger["Activity reference"],
                            finance_action="retry_authorized" if trigger["Activity type"] == "failed" else "cancelled")
            elif cid and key == f"issue:finance-{cid}-late-transfer":
                late = [r for r in requests.values() if r["claim_id"] == cid and
                        r["status"] == "cancelled" and paid.get(r["request_id"], 0) > 0]
                if len(late) == 1:
                    rid = late[0]["request_id"]
                    step.update(request_id=rid, revision=late[0]["revision"])
                    if late_by_request[rid]:
                        step.update(finance_action="resolution", late_transfer_ids=late_by_request[rid])

        financial_steps = []
        if process and "initiation_id" not in step and process["status"] == "confirmed":
            financial_steps = [requests[r] for r in process["original_request_ids"]]
        elif cid and key == f"issue:finance-{cid}-overpayment":
            financial_steps = [r for r in requests.values() if r["claim_id"] == cid and
                               (paid.get(r["request_id"], 0) > r["amount_cents"] or any(
                                   a["Request reference"] == r["request_id"] and a["Activity type"] == "refund"
                                   for a in admitted.values()))]
            if len(financial_steps) == 1:
                step.update(request_id=financial_steps[0]["request_id"], finance_action="resolution",
                            next_action=f"Provide Finance resolution for {financial_steps[0]['request_id']}")
        for request in financial_steps:
            rid = request["request_id"]
            claim = claims[request["claim_id"]]
            if process and (claim["trip_id"], claim["trip_revision"]) != (process["trip_id"], process["trip_revision"]):
                # The earlier request retains its own trip and claim revision.
                revision = request["revision"]
                if ("intake_workpaper" in snapshot and request["status"] == "cancelled"
                        and paid.get(rid, 0) > 0 and claim.get("authorized_cents") is None):
                    disposed = {d["event_id"] for d in request.get("finance_dispositions", [])}
                    transfers = [k for k in late_by_request[rid] if k not in disposed]
                    amount = paid[rid]
                    if transfers:
                        step["next_action"] += (f". Trace EUR {amount // 100}.{amount % 100:02d} net paid "
                        f"({', '.join(transfers)}) on cancelled {rid}, revision {revision}, and record its disposition. "
                        f"Claim revision {claim['revision']} on {claim['trip_id']} still needs fresh approvals")
            else:
                revision = claim["revision"]
            actions = []
            if process:
                actions.append(("resolution", f"Resolve the original request {rid}"))
            if paid.get(rid, 0) > request["amount_cents"]:
                actions.append(("refund", f"Verify a refund linked to the excess payment on {rid}"))
            for kind, action in actions:
                extra = dict(step, item_id=f"{key}:{rid}:{kind}", subject_type="claim",
                    subject_id=request["claim_id"], revision=revision, request_revision=request["revision"],
                    request_id=rid, finance_action=kind, source_ids=["registers"], expected_source_ids=["registers"],
                    missing_fact=action, next_action=action)
                if kind == "resolution" and late_by_request[rid]:
                    extra["late_transfer_ids"] = late_by_request[rid]
                if kind == "refund":
                    extra["refund_basis"] = dict(excess_cents=paid[rid] - request["amount_cents"],
                        transfer_ids=[k for k, r in admitted.items() if r["Request reference"] == rid
                                      and r["Activity type"] == "settled"],
                        previous_refunds=[k for k, r in admitted.items() if r["Request reference"] == rid
                                          and r["Activity type"] == "refund"])
                grouped[case_id].append(extra)

    return grouped


def advance_cases(snapshot, items, prior_cases, sheets, updates, receipts, confirmations):
    """Build the next operator view. Keep unproven work open across batches."""
    grouped = _actions(snapshot, items, sheets)
    claims = {c["claim_id"]: c for c in snapshot["claims"]}
    cases = {}
    changes = []
    batch = snapshot["batch_id"]
    for case_id in sorted(set(grouped) | set(prior_cases)):
        old = prior_cases.get(case_id, {})
        incoming = {s["item_id"]: s for s in grouped[case_id]}
        previous = {s["item_id"]: s for s in old.get("steps", [])}
        issue_ids = {s["issue_record_id"] for s in incoming.values() if s.get("issue_record_id")}
        # A claim status summarizing a cancellation or payment issue adds no separate action.
        if any(s.get("cancellation_id") or s["item_id"].startswith("issue:finance-") for s in incoming.values()):
            for key in list(incoming):
                if key.endswith(":reason") and any(term in incoming[key]["reason"].lower() for term in
                        ("cancellation", "finance payment attempt", "overpayment", "exceeds", "transfer")):
                    del incoming[key]
        steps, opened, results = [], [], []
        for key in sorted(set(incoming) | set(previous)):
            prior = previous.get(key)
            if prior and prior["status"] != "open" and key not in incoming:
                steps.append(prior)
                continue
            step = dict(incoming.get(key) or prior)
            step["opened_in"] = prior["opened_in"] if prior else batch
            if prior and prior["status"] == "open" and "refund_basis" in prior:
                step["refund_basis"] = prior["refund_basis"]
            result = step_result(step, snapshot, sheets, updates, receipts, confirmations)
            if result:
                if prior and prior["status"] == result["status"] and prior["evidence"] == result["evidence"]:
                    steps.append(prior)
                    continue
                step.update(result, ended_in=batch)
                results.append(step)
            elif not prior or prior["status"] != "open":
                step["opened_in"] = batch
                opened.append(key)
            steps.append(step)
        subject = case_id.split(":", 1)[1]
        claim = claims.get(subject)
        active = sorted((s for s in steps if s["status"] == "open"), key=_priority)
        if not active and claim and claim["status"] == "held":
            trip = next(t for t in sheets["Trips"] if t["Trip reference"] == claim["trip_id"])
            person = next(p for p in sheets["People"] if p["Employee ID"] == trip["Employee ID"])
            key = f"claim:{subject}:r{claim['revision']}:recheck"
            review = dict(item_id=key, run_id=snapshot["run_id"], batch_id=batch, opened_in=batch,
                          subject_type="claim", subject_id=subject, revision=claim["revision"], status="open",
                          owner=person["Administration reviewer"], source_ids=["registers"],
                          expected_source_ids=["registers"], reason=claim["reason"],
                          missing_fact="Recalculated claim after the evidence update",
                          next_action="Recheck the revised evidence and record the resulting claim state")
            steps = [s for s in steps if s["item_id"] != key]
            steps.append(review)
            opened.append(key)
            active.append(review)
        next_step = active[0] if active else {}
        cancellations = [c["cancellation_id"] for c in snapshot["travel_cancellations"]
                         if subject in c["affected_claim_ids"] or (not case_id.startswith("claim:")
                         and c["cancellation_id"] == subject)]
        case = dict(case_id=case_id, subject_id=subject, revision=claims.get(subject, {}).get("revision"),
                    cancellation_ids=cancellations, run_id=snapshot["run_id"], batch_id=batch,
                    status="open" if active else "closed", next_owner=next_step.get("owner"),
                    next_action=next_step.get("next_action"), next_step_id=next_step.get("item_id"),
                    open_step_count=len(active), issue_record_ids=sorted(issue_ids), steps=steps)
        cases[case_id] = case
        if opened or results or any(old.get(k) != case[k] for k in ("next_step_id", "next_owner", "next_action")):
            change = dict(case_id=case_id, status=case["status"], next_owner=case["next_owner"],
                                next_step_id=case["next_step_id"], next_action=case["next_action"],
                                previous_owner=old.get("next_owner"), opened_step_ids=opened, step_results=results)
            if case["status"] == "closed" and subject in claims:
                claim = claims[subject]
                change["current_claim"] = dict(revision=claim["revision"], status=claim["status"],
                        authorized_cents=claim["authorized_cents"], decision_ids=claim["decision_ids"],
                        snapshot=f"batches/{batch}.json")
            changes.append(change)
    return cases, changes
