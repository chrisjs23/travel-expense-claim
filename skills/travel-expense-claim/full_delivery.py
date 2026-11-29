"""Render the current CSV, operational queue and handoff from sealed snapshots."""

import argparse
import hashlib
import json
import os
from collections import Counter
from pathlib import Path
from tempfile import NamedTemporaryFile

from claims_csv import render_claims
from case_queue import advance_cases
from event_history import visible_registers
from revision_review import canonical_claim_decisions
from receipts import load_receipts
from handoff_money import handoff_totals
from queue_run import _queue, _confirmed_responses, verify_case_actions
from updates import read_updates
from snapshot_chain import business_layout, check_prefix, file_link
from workbook import load_registers
from fx_delivery import read_bound_rate, merge_rate
from eligibility import conversion_rate


def _json(value):
    return (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode()


def _seal(path, content):
    if path.exists():
        if path.is_symlink() or path.read_bytes() != content:
            raise ValueError(f"Sealed output differs: {path}; create a linked new run")
        return
    # Publish a complete file exclusively, including when two operators retry together.
    temporary = NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", delete=False)
    try:
        with temporary as file:
            file.write(content)
            file.flush()
            os.fsync(file.fileno())
        try:
            os.link(temporary.name, path)
        except FileExistsError:
            if path.is_symlink() or path.read_bytes() != content:
                raise ValueError(f"Sealed output differs: {path}; create a linked new run")
    finally:
        Path(temporary.name).unlink(missing_ok=True)


def _report(run, snapshots, queues, history, sheets, registers, receipts):
    final = snapshots[-1]
    totals = handoff_totals(final, sheets)
    def eur(amount):
        sign = "-" if amount < 0 else ""
        return f"{sign}{abs(amount) // 100:,}.{abs(amount) % 100:02d}"
    replay = run / "replay.json"
    if replay.exists():
        origin = json.loads(replay.read_text())
        if origin.get("mode") != "offline-replay" or not origin.get("source_run"):
            raise ValueError("Replay provenance is incomplete")
        provenance = f"Offline replay of `{origin['source_run']}`. [Replay record](replay.json)."
        if "implementation_revision" in origin:
            provenance += f" Implementation revision `{origin['implementation_revision']}`."
        if origin.get("errata") == "replay-errata.json":
            provenance += " [Historical replay correction](replay-errata.json)."
    elif (run / "capture-gaps.json").is_file():
        provenance = "Fresh source capture."
    else:
        raise ValueError("Missing fresh capture or offline replay provenance")
    if registers.get("business_version"):
        header = ((registers.get("http_etag") or registers["http_last_modified"] or registers.get("legacy_http_revision"))
                  if "http_last_modified" in registers else registers.get("version")) or "unavailable"
        provenance += f" Workbook record set `{registers['business_version']}`. HTTP revision header: {header}."
    counts = Counter(x["status"] for x in final["claims"])
    lines = ["# Travel expense operations handoff", "",
             f"Run `{run.name}`. {provenance} [Source manifest](sources.json).", "",
             "## Reconciliation", "",
             f"Batch `{final['batch_id']}` includes {len(final['claims'])} claims. "
             + ", ".join(f"{value} {key}" for key, value in sorted(counts.items())) + ".", "",
             "| Measure | EUR |", "| --- | ---: |"]
    if final.get("operational_handoff") == "case-actions-v1":
        for label, key in (("Payable authorized balances", "payable_cents"),
                           ("Known held entitlement", "known_held_cents"),
                           ("Supported lines within unknown claim totals", "supported_within_unknown_cents"),
                           ("Total confirmed net cash", "total_cash_cents"),
                           ("Cash reconciled to current authorization", "reconciled_cash_cents"),
                           ("Unreconciled confirmed cash", "unreconciled_cash_cents"),
                           ("Outstanding accepted commitments", "outstanding_accepted_cents"),
                           ("Available budget", "available_budget_cents")):
            lines.append(f"| {label} | {eur(totals[key])} |")
        lines.extend(["", f"{totals['unknown_claim_totals']} claims have unknown totals. "
                      f"The [latest snapshot](batches/{final['batch_id']}.json) shows the expense lines and evidence. "
                      "The [claims CSV](claims.csv) shows the claim totals."])
    else:
        for label, key in (("Current authorized entitlement", "authorized_cents"),
                       ("Confirmed net paid on currently authorized claims", "paid_cents"),
                       ("Authorized entitlement less corresponding net paid", "difference_cents"),
                       ("Confirmed net paid without current claim authority", "paid_without_current_authority_cents"),
                       ("Held estimates without current authority", "held_estimate_cents"),
                       ("Accepted commitments including settled requests", "accepted_cents")):
            lines.append(f"| {label} | {eur(totals[key])} |")
        lines.extend(["", f"Outstanding accepted requests: EUR {eur(totals['outstanding_accepted_cents'])}.",
                  f"Total confirmed transfers less linked refunds across all claims: EUR "
                  f"{eur(totals['paid_cents'] + totals['paid_without_current_authority_cents'])}.",
                  f"Authorized entitlement less all confirmed net payments: EUR "
                  f"{eur(totals['difference_cents'] - totals['paid_without_current_authority_cents'])}.",
                  f"{sum(x['allowed_cents'] is None for x in final['claims'])} claims have unknown entitlement. "
                  "[Current claim rows](claims.csv)."])
    if (final.get("operational_handoff") != "case-actions-v1"
            and final.get("balance_basis") == "current-authorization"):
        unresolved = sum(c["balance_cents"] is None for c in final["claims"])
        lines.append(f"{unresolved} claims have a blank balance pending current authorization. "
                     "See Unresolved work for owners and next actions. Paid cents include transfers on earlier requests.")
    if "payment_proposals" in final:
        open_proposals = [p for p in final["payment_proposals"] if p["status"] == "proposed"]
        lines.extend(["", "## Local payment proposals", "",
                      f"{len(final['payment_proposals'])} proposals prepared across all batches. "
                      f"{len(open_proposals)} awaiting Finance acceptance. "
                      f"[Proposal history and accepted requests](batches/{final['batch_id']}.json)."])
        for proposal in open_proposals:
            lines.append(f"- {proposal['request_id']} ({proposal['claim_id']} r{proposal['revision']}): "
                         f"EUR {eur(proposal['amount_cents'])}, prepared in {proposal['prepared_in']}.")
    for r in totals["outstanding_requests"]:
        lines.append(f"- {r['request_id']} ({r['claim_id']}): EUR {eur(r['outstanding_cents'])} outstanding.")
    if final.get("repair_queue_view") == "cases":
        lines.extend(_case_report(queues, history, final.get("operational_handoff") == "case-actions-v1"))
    else:
        lines.extend(_item_report(snapshots, queues, history))
    request_heading = "Linked requests" if final.get("cancellation_reconciliation") == "request-bound" else "Original requests"
    lines += [
              "", "## Cancellation processes", "",
              f"| Process | Target | Status | Financial status | Next owner | {request_heading} |",
              "| --- | --- | --- | --- | --- | --- |"]
    for item in final["travel_cancellations"]:
        lines.append(f"| {item['cancellation_id']} | {item['target_type']} {item[item['target_type'] + '_id']} | "
                     f"{item['status']} | {item['financial_status']} | {item['next_owner'] or ''} | "
                     f"{', '.join(item.get('request_ids', item['original_request_ids']))} |")
    no_claim = [x["cancellation_id"] for x in final["travel_cancellations"] if not x["affected_claim_ids"]]
    unresolved = [x["cancellation_id"] for x in final["travel_cancellations"]
                  if x["financial_status"] == "unresolved"]
    lines += ["", "Claimless cancellation processes: " + (", ".join(no_claim) or "none") + ". "
              "Financially unresolved processes: " + (", ".join(unresolved) or "none") + ". "
              "Business confirmation does not itself cancel a Finance request.",
              "", "## Provenance and limits", "",
              "All five retained inputs are hash-bound in `sources.json`; each snapshot binds its predecessor. "
              "The final queue and report are local outputs. No booking, approval, request dispatch or "
              "money movement was performed.", ""]
    if final.get("cancellation_reconciliation") == "request-bound":
        interview_hash = "f024c002b08abba9d76d34220f8c42104b6867270138869980fca1979ead3aab"
        lines.extend(["", "## Follow-up evidence", "",
            "The Travel Administration lead identifies `DW-D-2` as the business workflow contract for version-bound review responsibilities and handoffs, including independent trip and permit cancellation.", "",
            "The lead identifies Review packets in the Decisions workbook as the location for the reviewed EUR entitlement and its calculation basis. The retained workbook contains a `Reviewed estimate (EUR)` field for permit estimates. In the claim packets the field is blank, and the packet contains no separate claim entitlement or calculation basis. The reviewer-visible claim amount therefore remains unrecorded in the retained records. Decision evidence preserves the locally calculated entitlement separately from the null reviewer-visible amount.", "",
            f"The answers are in the cumulative interview export at lines 275–295. [Interview transcript](../../../interviews/project-d-travel-expense-claim-20261129-0428.md), SHA-256 `{interview_hash}`. [Retained Decisions workbook](retained/registers.xlsx)."])
    elif "http_last_modified" in registers:
        lines.extend(["", "## Review evidence to obtain", "",
            "Travel Administration and the operations lead own two source questions. "
            "The native claim packets identify costs and decisions. They do not give the numeric claim amount each "
            "reviewer saw. Request the dated reviewer-facing amount and calculation basis if that fact is needed. "
            "The workbook identifies itself as SRC-D-3. Ask the lead or facilitator for the authoritative mapping "
            "of the separate DW-D-2 workflow reference before interpreting that label as a verified workflow version.", ""])
    deliveries = {s["fx_delivery"]["sha256"]: (s["batch_id"], s["fx_delivery"]) for s in snapshots if "fx_delivery" in s}
    if deliveries:
        if any(d["source_kind"] == "test-fixture" for _, d in deliveries.values()):
            lines[0] = "# Isolated FX demonstration"
            lines[2:2] = ["This run uses an example rate to demonstrate how a claim changes when FX evidence arrives.", ""]
        lines.extend(["## Supplemental FX review", ""])
        for batch, d in deliveries.values():
            kind = "Test fixture" if d["source_kind"] == "test-fixture" else "Finance export"
            lines.append(f"- {batch} · {kind}. [Retained FX record]({d['path']})")
        cases = {c["subject_id"]: c for c in queues[-1]}
        for c in final["claims"]:
            if not any("fx_evidence" in line for line in c["lines"]):
                continue
            case = cases.get(c["claim_id"])
            lines.extend(["", f"### {c['claim_id']} revision {c['revision']}", "",
                          "| Expense | Original cost | EUR per unit | Calculated EUR |",
                          "| --- | ---: | ---: | ---: |"])
            for line in c["lines"]:
                receipt = receipts.get(line["cost_id"], {})
                ev = line.get("fx_evidence", {})
                original = f"{receipt['currency']} {receipt['gross_amount']}" if receipt else "Unknown"
                amount = eur(line["allowed_cents"]) if line["allowed_cents"] is not None else "Pending"
                rate = ev.get("eur_per_unit")
                if rate is None and receipt:
                    paid = [r["Paid date"] for r in sheets["Merchant payments"] if r["Expense reference"] == line["cost_id"]
                            and r["Receipt reference"] == receipt["receipt_id"] and r["Payment status"] == "settled"]
                    if len(paid) == 1 and paid[0]:
                        rate = conversion_rate(receipt["currency"], paid[0], sheets["FX"])
                lines.append(f"| {line['cost_id']} ({receipt.get('category', 'unclassified')}) | "
                             f"{original} | {rate if rate is not None else 'Pending'} | {amount} |")
            authorized = f"EUR {eur(c['authorized_cents'])} authorized" if c.get("authorized_cents") is not None else "approval outstanding"
            lines.extend(["", f"Claim {c['status']}, {authorized}, EUR {eur(c['paid_cents'])} paid."])
            if case:
                step = next(s for s in case["steps"] if s["item_id"] == case["next_step_id"])
                cost = f" for {step['cost_id']}" if step.get("cost_id") else ""
                lines.append(f"Next owner **{case['next_owner']}**. {case['next_action']}{cost}.")
        lines.append("")
    return "\n".join(lines).encode()


def _item_report(snapshots, queues, history):
    lines = ["", "## Batch-linked changes", "",
             "| Batch | Claims | Finance IDs admitted | Open queue items | New | Left open queue | Updated |",
             "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for snapshot, queue, entry in zip(snapshots, queues, history):
        lines.append(f"| {snapshot['batch_id']} | {len(snapshot['claims'])} | "
                     f"{len(snapshot['admitted_event_ids'])} | {len(queue)} | "
                     f"{len(entry['new_item_ids'])} | {len(entry['left_open_queue_item_ids'])} | {len(entry['changed_items'])} |")
    lines += ["", "[Queue history and changes](repair-queue-history.json)."]
    for entry in history:
        batch = entry["batch_id"]
        lines.append(f"- [{batch} open work](repair-queue-{batch}.json)")
        for response in entry["verified_responses"]:
            lines.append(f"  - {response['event_id']} closed the supervisor confirmation for "
                         f"{response['cancellation_id']}. Financial status: {response['financial_status']}.")
    lines += [
              "", "## Unresolved work", "",
              "| Subject and revision | Missing fact | Responsible person | Next action | Issue |",
              "| --- | --- | --- | --- | --- |"]
    for item in queues[-1]:
        subject = f"{item['subject_id']} r{item['revision']}" if item["revision"] is not None else item["subject_id"]
        cells = [subject, item["missing_fact"], item["owner"], item["next_action"], item.get("issue_record_id", "")]
        lines.append("| " + " | ".join(cell.replace("|", "\\|").replace("\n", " ") for cell in cells) + " |")
    return lines


def _case_report(queues, history, operational=False):
    lines = ["", "## Batch-linked changes", "",
             "| Batch | Open cases | Outstanding steps |", "| --- | ---: | ---: |"]
    for entry in history:
        batch = entry["batch_id"]
        lines.append(f"| [{batch}](repair-queue-{batch}.json) | {entry['open_case_count']} | {entry['open_step_count']} |")
    lines.extend(["", "[Case transitions and supporting records](repair-queue-history.json).", "",
                  "| Batch | Repair case | Triggering records | Result |" if operational else
                  "| Batch | Repair case | Evidence received | Result |",
                  "| --- | --- | --- | --- |"])
    for queue, entry in zip(queues, history):
        cases = {case["case_id"]: case for case in queue}
        for change in entry["case_changes"]:
            results = change["step_results"]
            refs = dict.fromkeys(f"{e.get('source_id', 'snapshot')} {e['reference']}"
                                 for step in results for e in step["evidence"])
            actions = Counter(s["status"] for s in results)
            if operational and entry["batch_id"] != "batch-1":
                opened = set(change["opened_step_ids"])
                carried = set(change.get("carried_step_ids", []))
                for step in cases.get(change["case_id"], {}).get("steps", []):
                    if step["item_id"] not in opened | carried:
                        continue
                    actions["opened" if step["item_id"] in opened else "carried"] += 1
                    source = step["transition_history"][-1]["references"].get("claim_source")
                    if source:
                        refs[f"{source['source_id']} page-{source['page']}"] = None
                    identifiers = step.get("late_transfer_ids") or step.get("cancellation_event_ids") or [
                        step.get("origin_event_id") or step.get("decision_id") or step.get("acceptance_id") or step.get("request_id")
                        or step.get("cost_id") or step.get("issue_record_id") or step["item_id"]]
                    refs.update(dict.fromkeys(identifiers))
            if not actions:
                continue
            outcome = ", ".join(f"{v} {k}" for k, v in actions.items())
            next_action = (f"{change['next_owner']} next. {change['next_action']}" if change["next_owner"]
                           else "Repair case closed")
            label = change["case_id"].split(":", 1)[-1]
            cancellations = dict.fromkeys(s["cancellation_id"] for s in results if s.get("cancellation_id"))
            label += "".join(f" / {cid}" for cid in cancellations if cid != label)
            lines.append(f"| {entry['batch_id']} | {label} | {', '.join(refs)} | {outcome}. {next_action} |")
    lines.extend(["", "## Unresolved work", "",
                  "| Case | Who acts next | Next action | Open steps | Issue references |",
                  "| --- | --- | --- | ---: | --- |"])
    for case in queues[-1]:
        label = case["subject_id"]
        if case["revision"] is not None:
            label += f" r{case['revision']}"
        related = [cid for cid in case["cancellation_ids"] if cid != case["subject_id"]]
        if related:
            label += " / " + ", ".join(related)
        cells = [label, case["next_owner"], case["next_action"], str(case["open_step_count"]),
                 ", ".join(case["issue_record_ids"])]
        lines.append("| " + " | ".join(cell.replace("|", "\\|").replace("\n", " ") for cell in cells) + " |")
    return lines


def deliver(run, write=True):
    manifest_bytes = (run / "sources.json").read_bytes()
    manifest = json.loads(manifest_bytes)
    if manifest["run_id"] != run.name:
        raise ValueError("Source manifest belongs to a different run")
    files = {x["source_id"]: x for x in manifest["files"]}
    workbook_path = run / files["registers"]["path"]
    receipts_path = run / files["receipts"]["path"]
    for item, path in ((files["registers"], workbook_path), (files["receipts"], receipts_path)):
        if hashlib.sha256(path.read_bytes()).hexdigest() != item["sha256"]:
            raise ValueError(f"Source hash mismatch: {item['source_id']}")
    workbook = load_registers(workbook_path)
    admitted_reviews = {}
    receipts = load_receipts(receipts_path)
    snapshots = []
    queues = []
    history = []
    previous = {}
    cases = {}
    updates = None
    # Add each delivery only at its own arrival boundary. Earlier snapshots are
    # rendered and proved against the rates available at that batch.
    batch_numbers = sorted(int(path.stem.split("-")[1]) for path in (run / "batches").glob("batch-*.json")
                           if path.stem != "batch-1-intake")
    if not batch_numbers or batch_numbers != list(range(1, len(batch_numbers) + 1)):
        raise ValueError("Batch snapshots are missing or out of order")
    check_prefix(run, manifest, batch_numbers[-1])
    predecessor = None if business_layout(manifest) else run / "batches/batch-1-intake.json"
    for batch in batch_numbers:
        snapshot_path = run / "batches" / f"batch-{batch}.json"
        snapshot = json.loads(snapshot_path.read_text())
        if (snapshot["run_id"] != run.name or snapshot["batch_id"] != f"batch-{batch}"
                or snapshot["source_binding"] != {"path": "../sources.json", "sha256": hashlib.sha256(manifest_bytes).hexdigest()}
                or snapshot["predecessor"] != (file_link(predecessor) if predecessor else None)):
            raise ValueError(f"Invalid run or snapshot binding in {snapshot_path.name}")
        predecessor = snapshot_path
        if snapshot.get("fx_delivery"):
            rate = read_bound_rate(run, snapshot, manifest)
            merge_rate(workbook, rate)
        sheets = workbook
        if snapshot.get("admission_rules") == "arrival-v1":
            sheets, _ = visible_registers(workbook, batch, manifest)
            admitted_reviews.update(canonical_claim_decisions(sheets, snapshot, batch))
            sheets["Review ledger"] = list(admitted_reviews.values())
        if snapshot.get("operational_handoff") == "case-actions-v1":
            verify_case_actions(snapshot)
            cases = snapshot["repair_cases"]
            changes = snapshot["repair_case_changes"]
        else:
            queue = _queue(snapshot, sheets, receipts)
            if snapshot.get("repair_queue_view") == "cases":
                if updates is None:
                    source = files["claim-updates"]
                    update_path = run / source["path"]
                    if hashlib.sha256(update_path.read_bytes()).hexdigest() != source["sha256"]:
                        raise ValueError("Source hash mismatch: claim-updates")
                    updates = read_updates(update_path)
                open_steps = [s for c in cases.values() for s in c["steps"] if s["status"] == "open"]
                confirmed = _confirmed_responses(open_steps, snapshot, sheets)
                arrived_updates = ([u for u in updates if u["arrival_batch"] <= batch]
                                   if snapshot.get("admission_rules") == "arrival-v1" else updates)
                cases, changes = advance_cases(snapshot, queue, cases, sheets, arrived_updates, receipts,
                                               {r["item_id"]: r for r in confirmed})
        if snapshot.get("repair_queue_view") == "cases":
            open_cases = [case for case in cases.values() if case["status"] == "open"]
            history.append(dict(run_id=run.name, batch_id=snapshot["batch_id"],
                                snapshot_sha256=hashlib.sha256(snapshot_path.read_bytes()).hexdigest(),
                                open_case_count=len(open_cases), open_step_count=sum(c["open_step_count"] for c in open_cases),
                                case_changes=changes))
            snapshots.append(snapshot)
            queues.append(open_cases)
            continue
        current = {item["item_id"]: item for item in queue}
        ids, previous_ids = set(current), set(previous)
        changes = []
        for key in sorted(ids & previous_ids):
            fields = {field: {"before": previous[key].get(field), "after": current[key].get(field)}
                      for field in sorted(set(previous[key]) | set(current[key]))
                      if field != "batch_id" and previous[key].get(field) != current[key].get(field)}
            if fields:
                changes.append(dict(item_id=key, fields=fields))
        history.append(dict(run_id=manifest["run_id"], batch_id=snapshot["batch_id"],
                            snapshot_sha256=hashlib.sha256(snapshot_path.read_bytes()).hexdigest(),
                            changed_items=changes, verified_responses=_confirmed_responses(previous.values(), snapshot, sheets),
                            open_item_count=len(queue), new_item_ids=sorted(ids - previous_ids),
                            left_open_queue_item_ids=sorted(previous_ids - ids),
                            continued_item_ids=sorted(ids & previous_ids)))
        snapshots.append(snapshot)
        queues.append(queue)
        previous = current
    outputs = {run / f"repair-queue-batch-{batch}.json": _json(queue)
               for batch, queue in enumerate(queues, 1)}
    outputs[run / "repair-queue-history.json"] = _json(history)
    outputs[run / "claims.csv"] = render_claims(snapshots[-1]).encode()
    outputs[run / "report.md"] = _report(run, snapshots, queues, history, sheets, files["registers"], receipts)
    if write:
        # A retry after interruption may find matching outputs. A differing
        # sealed output always needs a linked new run.
        for path, data in outputs.items():
            _seal(path, data)
    return outputs


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    args = parser.parse_args()
    outputs = deliver(args.run)
    print(f"Verified or wrote {len(outputs)} outputs in {args.run}")
