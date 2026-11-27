"""Build and update a local, evidence-bound repair queue."""


def build_queue(snapshot, actors=None, facts_by_cost=None):
    """Return open work items for unresolved lines, held claim reasons and cancellations."""
    run_id = snapshot["run_id"]
    batch_id = snapshot["batch_id"]
    items = []
    actors = actors or {}
    facts_by_cost = facts_by_cost or {}

    for claim in snapshot.get("claims", []):
        claim_id = claim["claim_id"]
        revision = claim["revision"]
        represented = set()
        for line in claim.get("lines", []):
            if line.get("status") != "unresolved":
                continue
            reason = line.get("reason", "Unresolved claim line")
            facts = facts_by_cost.get(line["cost_id"], {})
            source_ids = list(line.get("source_ids", []))
            if facts.get("receipt") and "receipts" not in source_ids:
                source_ids.append("receipts")
            if facts.get("merchant") and "registers" not in source_ids:
                source_ids.append("registers")
            if "receipt or settled merchant proof missing" in reason:
                if facts.get("receipt") and not facts.get("merchant"):
                    reason = "Settled merchant payment proof missing"
                elif facts.get("merchant") and not facts.get("receipt"):
                    reason = "Receipt missing"
            item_id = f"claim:{claim_id}:r{revision}:line:{line['cost_id']}"
            represented.add(reason)
            expected_source = "registers" if any(part in reason for part in ("FX rate", "merchant payment", "cap")) else "receipts"
            actor = actors.get(claim_id, {})
            items.append({
                "item_id": item_id, "subject_type": "claim", "subject_id": claim_id,
                "revision": revision, "run_id": run_id, "batch_id": batch_id,
                "source_ids": source_ids,
                "expected_source_ids": [expected_source],
                "reason": reason, "missing_fact": reason,
                "owner": actor.get("finance") if "FX rate" in reason or "cap" in reason
                         else actor.get("employee") or claim.get("next_owner"),
                "next_action": "Supply or validate the specific missing line fact",
                "status": "open",
            })
        reason = claim.get("reason", "")
        if (claim.get("status") == "held" and reason and reason not in represented
                and not (represented and reason == "Line evidence or monetary basis unresolved")):
            source_ids = sorted({source_id for line in claim.get("lines", [])
                                 for source_id in line.get("source_ids", [])})
            actor = actors.get(claim_id, {})
            owner = (actor.get("employee") if "revised trip evidence" in reason else
                     actor.get("budget_owner") if "funding review" in reason else
                     actor.get("administration")) or claim.get("next_owner")
            items.append({
                "item_id": f"claim:{claim_id}:r{revision}:reason",
                "subject_type": "claim", "subject_id": claim_id,
                "revision": revision, "run_id": run_id, "batch_id": batch_id,
                "source_ids": source_ids, "reason": reason, "missing_fact": reason,
                "expected_source_ids": ["registers"],
                "owner": owner,
                "next_action": "Address the recorded hold or return reason",
                "status": "open",
            })

    issue_by_id = {issue["record_id"]: issue for issue in snapshot.get("issues", [])}
    for cancellation in snapshot.get("travel_cancellations", []):
        for issue_id in cancellation.get("issue_record_ids", []):
            issue = issue_by_id[issue_id]
            affected = cancellation.get("affected_claim_ids", [])
            finance_actor = actors.get(affected[0], {}).get("finance") if affected else None
            revision = cancellation.get("trip_revision") if cancellation.get("target_type") == "trip" else cancellation.get("permit_revision")
            subject_id = cancellation.get("trip_id") if cancellation.get("target_type") == "trip" else cancellation.get("permit_id")
            items.append({
                "item_id": f"cancellation:{cancellation['cancellation_id']}:{issue_id}",
                "subject_type": cancellation["target_type"], "subject_id": subject_id,
                "revision": revision, "run_id": run_id, "batch_id": batch_id,
                "source_ids": ["registers"],
                "cancellation_event_ids": list(cancellation.get("admitted_cancellation_event_ids", [])),
                "expected_source_ids": ["registers"],
                "reason": issue["reason"], "missing_fact": issue["resolution_needed"],
                "owner": finance_actor or issue["owner"],
                "next_action": issue["resolution_needed"],
                "status": "open",
            })
    return items


def apply_evidence(queue, evidence, validator=None):
    """Close only items exactly identified by explicitly verified evidence.

    The caller supplies a validator that checks the record against retained
    source content. Without that validator, no item can be closed. The input
    queue is not mutated; malformed or mismatched evidence raises ValueError.
    """
    records = [evidence] if isinstance(evidence, dict) else list(evidence)
    by_id = {item["item_id"]: item for item in queue}
    close_ids = set()
    for record in records:
        item_id = record.get("item_id")
        item = by_id.get(item_id)
        if item is None:
            raise ValueError(f"Unknown queue item: {item_id}")
        if (record.get("verified") is not True
                or record.get("subject_id") != item["subject_id"]
                or record.get("revision") != item["revision"]
                or record.get("source_id") not in item["expected_source_ids"]
                or validator is None or not validator(record, item)):
            raise ValueError(f"Evidence does not match queue item: {item_id}")
        close_ids.add(item_id)
    return [dict(item, status="closed") if item["item_id"] in close_ids else dict(item)
            for item in queue]
