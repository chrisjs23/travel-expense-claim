"""Check source coverage, snapshot links and money; replay retained inputs offline."""

import argparse
import hashlib
import json
import shutil
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from jsonschema import Draft202012Validator

from batch1 import batch_one, cents
from batch2 import batch_two
from cancellation_reconciliation import cancellations_through
from event_history import native_arrivals
from first_batch import first_batch
from fx_delivery import merge_rate, read_bound_rate
from later_batches import apply_batch
from review_context import current_role_decisions
from queue_run import verify_case_actions
from revision_review import canonical_claim_decisions, decision_payload_fingerprint
from receipts import load_receipts
from updates import read_updates
from source_inventory import source_index
from verify_capture import require_compatible
from snapshot_chain import business_layout, check_prefix, intake_path
from workbook import load_registers


def _batches(run):
    numbers = sorted(int(path.stem.split("-")[1]) for path in (run / "batches").glob("batch-*.json")
                     if path.stem != "batch-1-intake")
    _require(numbers == list(range(1, len(numbers) + 1)),
             "Missing prior or current batch snapshot, or batches out of order")
    return ("batch-1-intake", *(f"batch-{number}" for number in numbers))


def _hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _historical_acceptance_matches_cancellation(snapshot, proposal, claim, acceptance,
                                               review_rows, review_packets):
    """Check an accepted basis whose approvals were retired later in this batch."""
    if snapshot.get("cancellation_reconciliation") != "request-bound" or not acceptance:
        return False
    when = acceptance["Activity time (UTC)"]
    if not when or not review_rows or not review_packets:
        return False
    when = when.replace(tzinfo=timezone.utc)
    basis = [item for item in snapshot["travel_cancellations"]
             if (item["trip_id"], item["trip_revision"]) == (proposal["trip_id"], proposal["trip_revision"])
             and (item["target_type"] == "trip" or (item["permit_id"], item["permit_revision"]) ==
                  (proposal.get("permit_id"), proposal.get("permit_revision")))]
    visible = cancellations_through(basis, when)
    later = [item for item in basis if item["status"] == "confirmed" and item not in visible]
    if (not later or any(item["status"] == "requested" for item in visible)
            or datetime.fromisoformat(proposal["latest_review_at"].replace("Z", "+00:00")) > when):
        return False
    reviewed_processes = {item["cancellation_id"] for item in visible}
    evidence = {item["decision_id"]: item for item in claim.get("decision_evidence", [])}
    decision_ids = proposal["decision_ids"]
    cost_ids = {line["cost_id"] for line in claim["lines"]}
    for decision_id in decision_ids:
        row, packet = review_rows.get(decision_id), review_packets.get(decision_id)
        proof = evidence.get(decision_id, {})
        if (not row or not packet or row["Subject reference"] != claim["claim_id"] or row["Subject type"] != "claim"
                or row["Revision"] != proposal["revision"] or proof.get("revision") != proposal["revision"]
                or proof.get("decision_payload_fingerprint") != decision_payload_fingerprint(row)
                or row["Decision time (UTC)"].replace(tzinfo=timezone.utc) > when
                or packet["Trip reference"] != proposal["trip_id"] or packet["Trip revision"] != proposal["trip_revision"]
                or set(str(packet["Travel cancellation references"] or "").splitlines()) != reviewed_processes
                or set(str(packet["Expense references"] or "").splitlines()) != cost_ids
                or proof.get("locally_calculated_entitlement_cents") != proposal["amount_cents"]):
            return False
    required = {"administration", "budget_owner", "supervisor"}
    if proposal["amount_cents"] > 100000:
        required.add("director")
    positions = current_role_decisions(decision_ids, review_rows)
    if not all(positions.get(role, {}).get("Outcome") == "approve" for role in required):
        return False
    amounts = {}
    for line in claim["lines"]:
        amount = line["allowed_cents"]
        for process in later:
            finding = line.get("cancellation_findings", {}).get(process["cancellation_id"], {})
            if finding.get("reviewed_before_hold_cents") is not None:
                amount = finding["reviewed_before_hold_cents"]
                break
        if amount:
            amounts[line["cost_id"]] = amount
    return (amounts == proposal.get("cost_amounts_cents") and list(amounts) == proposal["cost_ids"]
            and sum(amounts.values()) == proposal["amount_cents"])


def _verify_proposals(snapshot, prior, requests, finance, review_rows=None, review_packets=None):
    proposals = snapshot["payment_proposals"]
    by_id = {p["request_id"]: p for p in proposals}
    _require(len(by_id) == len(proposals), "Duplicate local proposal")
    for old in prior:
        current = by_id.get(old["request_id"])
        _require(current and all(current[key] == value for key, value in old.items()
                                 if key not in ("status", "acceptance_event_id")), "Proposal basis changed")
        if old["acceptance_event_id"]:
            _require(current == old, "Original proposal acceptance changed")
    claims = {c["claim_id"]: c for c in snapshot["claims"]}
    accepted = set()
    for p in proposals:
        if p["prepared_in"] == snapshot["batch_id"]:
            c = claims[p["claim_id"]]
            reviewed_amount = c["authorized_cents"]
            if (snapshot.get("admission_rules") == "arrival-v1" and p["status"] == "accepted"
                    and any(i["record_id"] in p["decision_ids"] for i in snapshot["issues"])):
                # A subsequent conflicting reply holds current authority. The accepted basis remains historical.
                reviewed_amount = c["allowed_cents"]
            current = (all(c[key] == p[key] for key in ("revision", "trip_id", "trip_revision", "decision_ids"))
                       and reviewed_amount == p["amount_cents"] > 0
                       and p["cost_ids"] == [line["cost_id"] for line in c["lines"] if line["allowed_cents"]])
            if not current:
                _require(p["status"] == "accepted"
                         and all(c[key] == p[key] for key in ("revision", "trip_id", "trip_revision"))
                         and _historical_acceptance_matches_cancellation(
                             snapshot, p, c, finance.get(p["acceptance_event_id"]), review_rows, review_packets),
                         f"Proposal differs from reviewed claim: {p['request_id']}")
        if p["status"] == "accepted":
            event = finance.get(p["acceptance_event_id"])
            request = requests.get(p["request_id"])
            _require(event and event["Activity type"] == "accepted"
                     and event["Activity reference"] in snapshot["admitted_event_ids"]
                     and event["Request reference"] == p["request_id"]
                     and cents(event["Obligation (EUR)"]) == p["amount_cents"]
                     and request and all(request[key] == p[key] for key in
                                         ("claim_id", "revision", "currency", "payee", "decision_ids")),
                     f"Acceptance differs from proposal: {p['request_id']}")
            accepted.add(p["request_id"])
        else:
            _require(p["status"] in ("proposed", "held", "superseded") and p["acceptance_event_id"] is None,
                     f"Invalid local proposal status: {p['request_id']}")
    _require(accepted == set(requests), "Finance commitments differ from accepted proposals")


def _verify_cancellation_fields(snapshot, trips, requests, finance_rows):
    """Tie request-bound cancellation summaries to accepted proposals and native records."""
    if snapshot.get("cancellation_reconciliation") != "request-bound":
        return
    proposals = {p["request_id"]: p for p in snapshot["payment_proposals"] if p["status"] == "accepted"}
    admitted = [finance_rows[event_id] for event_id in snapshot["admitted_event_ids"]]
    trip_rows = {(row["Trip reference"], row["Trip revision"]): row for row in trips}
    for process in snapshot["travel_cancellations"]:
        target_basis = [p for p in proposals.values()
                        if (p["trip_id"], p["trip_revision"]) ==
                        (process["trip_id"], process["trip_revision"])
                        and (process["target_type"] == "trip" or
                             (p["permit_id"], p["permit_revision"]) ==
                             (process["permit_id"], process["permit_revision"]))]
        expected_ids = [p["request_id"] for p in target_basis]
        cutoff = datetime.fromisoformat((process["confirmed_at"] or process["requested_at"]).removesuffix("Z"))
        original = [p["request_id"] for p in target_basis
                    if finance_rows[p["acceptance_event_id"]]["Activity time (UTC)"] <= cutoff]
        _require(process["original_request_ids"] == original, f"Original cancellation basis differs: {process['cancellation_id']}")
        finances = process.get("request_finances", [])
        _require(process.get("request_ids") == expected_ids
                 and [f.get("request_id") for f in finances] == expected_ids,
                 f"Cancellation request links differ from accepted proposals: {process['cancellation_id']}")
        for proposal, detail in zip(target_basis, finances):
            rid = proposal["request_id"]
            request = requests.get(rid)
            rows = [row for row in admitted if row["Request reference"] == rid]
            _require(request is not None, f"Cancellation request missing: {rid}")
            event_ids = [row["Activity reference"] for row in rows]
            type_ids = {kind: [row["Activity reference"] for row in rows if row["Activity type"] == kind]
                        for kind in ("settled", "refund", "resolution")}
            refund_links = [dict(refund_id=row["Activity reference"],
                                 transfer_id=row["Original activity reference"],
                                 amount_cents=cents(row["Amount (EUR)"]))
                            for row in rows if row["Activity type"] == "refund"]
            net_paid = sum(cents(row["Amount (EUR)"]) * (1 if row["Activity type"] == "settled" else -1)
                           for row in rows if row["Activity type"] in ("settled", "refund"))
            obligation = 0 if request["status"] == "cancelled" else request["amount_cents"]
            expected = dict(event_ids=event_ids, transfer_ids=type_ids["settled"],
                            refund_ids=type_ids["refund"], resolution_event_ids=type_ids["resolution"],
                            refund_links=refund_links, accepted_cents=proposal["amount_cents"],
                            obligation_cents=obligation, outstanding_cents=max(obligation - net_paid, 0),
                            net_paid_cents=net_paid)
            for key in ("claim_id", "revision", "trip_id", "trip_revision", "permit_id", "permit_revision",
                        "decision_ids", "cost_ids"):
                expected[key] = proposal[key]
            _require(all(detail.get(key) == value for key, value in expected.items()),
                     f"Cancellation request finance differs from native records: {process['cancellation_id']}/{rid}")

    states = {(item["trip_id"], item["trip_revision"]): item for item in snapshot.get("travel_states", [])}
    _require(len(states) == len(snapshot["travel_states"]) and set(states) == set(trip_rows),
             "Travel state inventory differs from native Trips")
    expected_states = {key: dict(trip_status="active",
                                 permit_status="active" if row["Permit reference"] else None)
                       for key, row in trip_rows.items()}
    for process in snapshot["travel_cancellations"]:
        key = (process["trip_id"], process["trip_revision"])
        row = expected_states.get(key)
        _require(row is not None, f"Cancellation trip missing from native Trips: {process['cancellation_id']}")
        if process["target_type"] == "trip" and row["trip_status"] != "cancelled":
            row["trip_status"] = "cancelled" if process["status"] == "confirmed" else "cancellation-requested"
        if row["permit_status"] is not None and row["permit_status"] != "cancelled":
            row["permit_status"] = "cancelled" if process["status"] == "confirmed" else "cancellation-requested"
    for key, item in states.items():
        native = trip_rows[key]
        expected = expected_states[key]
        _require(item["permit_id"] == native["Permit reference"]
                 and item["permit_revision"] == native["Permit revision"]
                 and item["trip_status"] == expected["trip_status"]
                 and item["permit_status"] == expected["permit_status"],
                 f"Travel state differs from native trip/cancellation records: {key[0]} r{key[1]}")


def verify_run(root, run_id):
    run = root / "artifacts/runs" / run_id
    manifest_path = run / "sources.json"
    manifest = json.loads(manifest_path.read_text())
    _require(manifest["run_id"] == run_id, "Source manifest run ID mismatch")
    sources = source_index(manifest)
    if business_layout(manifest):
        require_compatible(run, manifest)
    for source_id, item in sources.items():
        _require(item["status"] == "read" and item["path"] and item["sha256"],
                 f"Source unavailable: {source_id}")
        _require(_hash(run / item["path"]) == item["sha256"], f"Source hash mismatch: {source_id}")
    sheets = load_registers(run / sources["registers"]["path"])
    receipts = load_receipts(run / sources["receipts"]["path"])
    updates = read_updates(run / sources["claim-updates"]["path"])
    review_rows = {x["Decision reference"]: x for x in sheets["Review ledger"]}
    admitted_reviews = {}
    schema = json.loads((root / "snapshot.schema.json").read_text())
    validator = Draft202012Validator(schema)
    snapshots = []
    cost_ids = set()
    trip_ids = set()
    decisions = set()
    batches = _batches(run)
    balance_basis = None
    fx_by_hash = {}
    modern = business_layout(manifest)
    if modern:
        _require(not (run / "batches/batch-1-intake.json").exists(), "Extra intake in business batches")
        check_prefix(run, manifest, len(batches) - 1)
    arrivals = native_arrivals(sheets, updates)
    for index, batch_id in enumerate(batches):
        path = intake_path(run, manifest) if index == 0 else run / "batches" / f"{batch_id}.json"
        _require(path.exists(), f"Missing prior or current snapshot: {path}")
        snapshot = json.loads(path.read_text())
        validator.validate(snapshot)
        if index > 4 and (run / "replies" / f"{batch_id}.json").exists():
            rate = read_bound_rate(run, snapshot, manifest)
            merge_rate(sheets, rate)
            fx_by_hash[snapshot["fx_delivery"]["sha256"]] = rate
        else:
            _require("fx_delivery" not in snapshot, f"Missing or unexpected supplemental rate: {batch_id}")
            if index > 4:
                _require(modern and index in arrivals, f"No native arrival for {batch_id}")
        if index == 0:
            admission_rules = snapshot.get("admission_rules")
            _require(admission_rules in (None, "arrival-v1"), "Unknown arrival admission rules")
            reconciliation = snapshot.get("cancellation_reconciliation")
            _require(reconciliation is None or reconciliation == "request-bound" and admission_rules,
                     "Unknown cancellation reconciliation rules")
            balance_basis = snapshot.get("balance_basis")
            operational_handoff = snapshot.get("operational_handoff")
            _require(operational_handoff is None or (operational_handoff == "case-actions-v1"
                     and reconciliation == "request-bound" and snapshot.get("repair_queue_view") == "cases"),
                     "Unknown operational handoff format")
            queue_view = snapshot.get("repair_queue_view")
            _require(queue_view in (None, "cases"), "Unknown repair queue view")
            _require(balance_basis in (None, "current-authorization"), "Unknown balance basis")
        else:
            _require(snapshot.get("operational_handoff") == operational_handoff, f"Operational handoff changed: {batch_id}")
            _require(snapshot.get("cancellation_reconciliation") == reconciliation,
                     f"Cancellation reconciliation rules changed: {batch_id}")
            _require(snapshot.get("admission_rules") == admission_rules, f"Arrival admission rules changed: {batch_id}")
            _require(snapshot.get("repair_queue_view") == queue_view, f"Repair queue view changed: {batch_id}")
            _require(snapshot.get("balance_basis") == balance_basis, f"Balance basis changed: {batch_id}")
        _require(snapshot["run_id"] == run_id and snapshot["batch_id"] == batch_id,
                 f"Snapshot identity mismatch: {batch_id}")
        binding = snapshot["source_binding"]
        _require(_hash(path.parent / binding["path"]) == binding["sha256"],
                 f"Source binding mismatch: {batch_id}")
        if index == 0 or (modern and index == 1):
            _require(snapshot["predecessor"] is None, "Intake predecessor must be null")
        else:
            predecessor = snapshot["predecessor"]
            _require(predecessor["path"] == f"{batches[index - 1]}.json",
                     f"Wrong predecessor path: {batch_id}")
            _require(_hash(path.parent / predecessor["path"]) == predecessor["sha256"],
                     f"Predecessor hash mismatch: {batch_id}")
        issue_ids = {x["record_id"] for x in snapshot["issues"]}
        _require(len(issue_ids) == len(snapshot["issues"]), f"Duplicate issues: {batch_id}")
        _require(all(x["owner"] and x["resolution_needed"] for x in snapshot["issues"]),
                 f"Unowned issue: {batch_id}")
        claim_by_id = {x["claim_id"]: x for x in snapshot["claims"]}
        request_by_id = {x["request_id"]: x for x in snapshot["requests"]}
        _require(len(claim_by_id) == len(snapshot["claims"]), f"Duplicate claim: {batch_id}")
        _require(len(request_by_id) == len(snapshot["requests"]), f"Duplicate request: {batch_id}")
        if admission_rules:
            admitted_reviews.update(canonical_claim_decisions(sheets, snapshot, index))
        if operational_handoff and index:
            verify_case_actions(snapshot)
        batch_reviews = admitted_reviews if admission_rules else review_rows
        for claim in snapshot["claims"]:
            trip_ids.add(claim["trip_id"])
            for line in claim["lines"]:
                cost_ids.add(line["cost_id"])
                _require(set(line["source_ids"]) <= set(sources),
                         f"Unknown line source: {claim['claim_id']}")
                if "fx_evidence" in line:
                    evidence = line["fx_evidence"]
                    rate = fx_by_hash.get(evidence["delivery_sha256"])
                    _require(rate and evidence["reference"] == rate["Rate reference"]
                             and evidence["currency"] == rate["Currency"]
                             and evidence["eur_per_unit"] == str(rate["EUR per currency unit"])
                             and evidence["rate_date"] == rate["Rate date"].date().isoformat(),
                             f"FX calculation lacks its source record: {line['cost_id']}")
            if balance_basis is None or index == 0:
                expected = None if claim["allowed_cents"] is None else claim["allowed_cents"] - claim["paid_cents"]
                _require(claim["balance_cents"] == expected, f"Balance mismatch: {batch_id}/{claim['claim_id']}")
            if claim["status"] == "held":
                _require(claim["next_owner"] and
                         f"claim-{claim['claim_id']}-r{claim['revision']}" in issue_ids,
                         f"Held claim has no current owner/issue: {batch_id}/{claim['claim_id']}")
            decisions.update(claim["decision_ids"])
            for decision_id in claim["decision_ids"]:
                row = batch_reviews.get(decision_id)
                _require(row and row["Subject type"] == "claim"
                         and row["Subject reference"] == claim["claim_id"]
                         and int(row["Revision"]) == claim["revision"],
                         f"Claim decision link mismatch: {decision_id}")
            if reconciliation == "request-bound":
                for version in [claim, *claim.get("revision_history", [])]:
                    for evidence in version.get("decision_evidence", []):
                        decision_id = evidence["decision_id"]
                        row = admitted_reviews.get(decision_id)
                        _require(row and row["Subject type"] == "claim"
                                 and row["Subject reference"] == claim["claim_id"]
                                 and int(row["Revision"]) == version["revision"],
                                 f"Historical claim decision context mismatch: {decision_id}")
                        decisions.add(decision_id)
        for request in snapshot["requests"]:
            _require(request["claim_id"] in claim_by_id, f"Orphan request: {request['request_id']}")
            decisions.update(request["decision_ids"])
            for decision_id in request["decision_ids"]:
                row = batch_reviews.get(decision_id)
                _require(row and row["Subject type"] == "claim"
                         and row["Subject reference"] == request["claim_id"]
                         and int(row["Revision"]) == request["revision"],
                         f"Request decision link mismatch: {decision_id}")
        cancellation_events = []
        for item in snapshot["travel_cancellations"]:
            trip_ids.add(item["trip_id"])
            _require(set(item["issue_record_ids"]) <= issue_ids,
                     f"Dangling cancellation issue: {batch_id}/{item['cancellation_id']}")
            _require(set(item["affected_claim_ids"]) <= set(claim_by_id),
                     f"Orphan affected claim: {item['cancellation_id']}")
            _require(set(item["original_request_ids"]) <= set(request_by_id),
                     f"Orphan original request: {item['cancellation_id']}")
            cancellation_events += item["admitted_cancellation_event_ids"]
        _require(len(cancellation_events) == len(set(cancellation_events)),
                 f"Duplicate cancellation event: {batch_id}")
        _require(not set(cancellation_events) & set(snapshot["admitted_event_ids"]),
                 f"Finance/cancellation event collision: {batch_id}")
        if batch_id != "batch-1-intake":
            arrival = int(batch_id.split("-")[1])
            finance_rows = {}
            cancellation_rows = {}
            for row in sorted(sheets["Finance activity"], key=lambda r: r["Arrival batch"]):
                if row["Arrival batch"] <= arrival:
                    finance_rows.setdefault(row["Activity reference"], row)
            for row in sorted(sheets["Travel cancellations"], key=lambda r: r["Arrival batch"]):
                if row["Arrival batch"] <= arrival:
                    cancellation_rows.setdefault(row["Cancellation activity reference"], row)
            _require(len(set(snapshot["admitted_event_ids"])) == len(snapshot["admitted_event_ids"]),
                     f"Duplicate admitted Finance event: {batch_id}")
            _require(set(snapshot["admitted_event_ids"]) <= set(finance_rows),
                     f"Finance event missing from source: {batch_id}")
            _require(set(finance_rows) - set(snapshot["admitted_event_ids"]) <= issue_ids,
                     f"Unowned unadmitted Finance event: {batch_id}")
            for event_id in snapshot["admitted_event_ids"]:
                row = finance_rows[event_id]
                request = request_by_id.get(row["Request reference"])
                _require(request and request["claim_id"] == row["Claim reference"]
                         and request["payee"] == row["Payee ID"]
                         and request["currency"] == row["Currency"],
                         f"Finance/request link mismatch: {batch_id}/{event_id}")
            _require(set(cancellation_events) <= set(cancellation_rows),
                     f"Cancellation event missing from source: {batch_id}")
            _require(set(cancellation_rows) - set(cancellation_events) <= issue_ids,
                     f"Unowned unadmitted cancellation event: {batch_id}")
            _require(("payment_proposals" in snapshot) == ("payment_proposals" in snapshots[0]),
                     "Missing or unexpected proposal history")
            if "payment_proposals" in snapshot:
                _verify_proposals(snapshot, snapshots[-1]["payment_proposals"], request_by_id, finance_rows,
                                  review_rows, {row["Decision reference"]: row for row in sheets["Review packets"]})
            if modern and reconciliation == "request-bound":
                _verify_cancellation_fields(snapshot, sheets["Trips"], request_by_id, finance_rows)
            paid = Counter()
            current_paid = Counter()
            for event_id in snapshot["admitted_event_ids"]:
                row = finance_rows[event_id]
                if row["Activity type"] not in ("settled", "refund"):
                    continue
                amount = cents(row["Amount (EUR)"])
                if row["Activity type"] == "refund":
                    amount = -amount
                claim_id = row["Claim reference"]
                paid[claim_id] += amount
                request = request_by_id[row["Request reference"]]
                if claim_by_id[claim_id]["revision"] in (request["revision"], request.get("resolution_revision")):
                    current_paid[claim_id] += amount
            for claim_id, claim in claim_by_id.items():
                if balance_basis == "current-authorization":
                    authorized = claim["authorized_cents"]
                    if authorized is None:
                        _require(claim["status"] == "held", f"Unknown balance without a hold: {batch_id}/{claim_id}")
                    expected = None if authorized is None else authorized - current_paid[claim_id]
                    _require(claim["balance_cents"] == expected, f"Authorized balance mismatch: {batch_id}/{claim_id}")
                _require(claim["paid_cents"] == paid[claim_id],
                         f"Net paid mismatch: {batch_id}/{claim_id}")
        snapshots.append(snapshot)
    _require(decisions <= set(review_rows), "Decision ID missing from retained workbook")
    decisions.update(admitted_reviews)
    unrepresented = {x["Decision reference"] for x in sheets["Review ledger"]
                     if x["Subject type"] == "claim"} - decisions
    _require(unrepresented <= {x["record_id"] for snapshot in snapshots for x in snapshot["issues"]},
             "Unowned claim decision outside snapshot history")
    _require({x["Trip reference"] for x in sheets["Trips"]} == trip_ids,
             "Trip inventory not fully represented")
    _require(set(receipts) <= cost_ids, "Receipt without observed expense")
    _require({x["Expense reference"] for x in sheets["Merchant payments"]} <= cost_ids,
             "Merchant payment not linked to observed cost")
    for update in updates:
        _require(update["arrival_batch"] < len(snapshots),
                 f"Update arrival has no snapshot: {update['claim_id']}")
        state = snapshots[update["arrival_batch"]]
        current = next((x for x in state["claims"] if x["claim_id"] == update["claim_id"]), None)
        _require((current and current["revision"] == update["revision"])
                 or f"update-{update['claim_id']}-r{update['revision']}" in
                 {x["record_id"] for x in state["issues"]},
                 f"Update not represented or owned: {update['claim_id']} r{update['revision']}")
    return dict(snapshots=len(snapshots) - int(modern), claims=len(snapshots[-1]["claims"]),
                costs=len(cost_ids), receipts=len(receipts),
                finance_events=len(snapshots[-1]["admitted_event_ids"]),
                cancellation_events=len(cancellation_events), issues=len(snapshots[-1]["issues"]))


def replay_run(root, run_id):
    """Rebuild in a temporary root, preserving observed source times and bytes."""
    run = root / "artifacts/runs" / run_id
    verify_run(root, run_id)
    with TemporaryDirectory(prefix="travel-replay-") as temporary:
        scratch = Path(temporary)
        scratch_run = scratch / "artifacts/runs" / run_id
        scratch_run.mkdir(parents=True)
        shutil.copy2(root / "snapshot.schema.json", scratch / "snapshot.schema.json")
        shutil.copy2(run / "sources.json", scratch_run / "sources.json")
        shutil.copytree(run / "retained", scratch_run / "retained")
        if (run / "replies").is_dir():
            shutil.copytree(run / "replies", scratch_run / "replies")
        manifest = json.loads((run / "sources.json").read_bytes())
        intake = json.loads(intake_path(run, manifest).read_bytes())
        first_batch(scratch, run_id, authorized_balances="balance_basis" in intake,
                    local_proposals="payment_proposals" in intake,
                    full_revision_review=intake.get("revision_review") == "full",
                    case_queue=intake.get("repair_queue_view") == "cases",
                    cost_scoped=intake.get("line_eligibility") == "cost-scoped",
                    arrival_rules=intake.get("admission_rules") == "arrival-v1",
                    request_bound=intake.get("cancellation_reconciliation") == "request-bound",
                    case_actions=intake.get("operational_handoff") == "case-actions-v1")
        batch_one(scratch, run_id)
        batch_two(scratch, run_id)
        for number in range(3, len(_batches(run))):
            apply_batch(scratch, run_id, number)
        for batch_id in _batches(run):
            name = f"{batch_id}.json"
            folder = intake_path(run, manifest).parent.name if batch_id == "batch-1-intake" else "batches"
            _require((scratch_run / folder / name).read_bytes() ==
                     (run / folder / name).read_bytes(),
                     f"Offline replay changed sealed snapshot: {name}")
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    result = verify_run(args.root, args.run_id)
    if args.replay:
        replay_run(args.root, args.run_id)
    print("Verified run: " + ", ".join(f"{key}={value}" for key, value in result.items())
          + ("; byte-identical offline replay" if args.replay else ""))
