"""Build and update a local, evidence-bound repair queue."""


def cost_basis(claim, line):
    """Identity fields that must remain stable to carry an open cost fact."""
    return {"trip_id": claim.get("trip_id"), "trip_revision": claim.get("trip_revision"),
            "claimant_id": claim.get("claimant_id"),
            **{field: line.get(field) for field in ("cost_id", "receipt_id", "currency", "claimed_amount")}}


def build_queue(snapshot, actors=None, facts_by_cost=None, evidence_facts=None):
    """Return open work items for unresolved lines, held claim reasons and cancellations."""
    run_id = snapshot["run_id"]
    batch_id = snapshot["batch_id"]
    items = []
    actors = actors or {}
    facts_by_cost = facts_by_cost or {}
    evidence_facts = evidence_facts or {}

    for claim in snapshot.get("claims", []):
        claim_id = claim["claim_id"]
        revision = claim["revision"]
        represented = set()
        for line in claim.get("lines", []):
            if line.get("status") != "unresolved":
                continue
            facts = evidence_facts.get((claim_id, line["cost_id"]),
                                      facts_by_cost.get(line["cost_id"], {}))
            source_ids = list(line.get("source_ids", []))
            for source, present in (("receipts", facts.get("receipt")), ("registers", facts.get("merchant"))):
                if present and source not in source_ids:
                    source_ids.append(source)
            findings = line.get("findings") or [line.get("reason", "Unresolved claim line")]
            if (snapshot.get("operational_handoff") == "case-actions-v1"
                    and any("receipt or settled merchant proof missing" in finding.lower() for finding in findings)):
                expanded = []
                for finding in findings:
                    if "receipt or settled merchant proof missing" not in finding.lower():
                        expanded.append(finding)
                    else:
                        if not facts.get("receipt"):
                            expanded.append("Receipt missing")
                        if not facts.get("merchant"):
                            expanded.append("Settled merchant payment proof missing")
                        if facts.get("receipt") and facts.get("merchant"):
                            expanded.append(finding)  # Keep an unresolved source contradiction visible.
                findings = expanded
            actor = actors.get(claim_id, {})
            for finding in findings:
                reason = finding
                if "receipt or settled merchant proof missing" in reason:
                    if facts.get("receipt") and not facts.get("merchant"):
                        reason = "Settled merchant payment proof missing"
                    elif facts.get("merchant") and not facts.get("receipt"):
                        reason = "Receipt missing"
                permit_hold = line.get("permit_finding") and reason.startswith("Permit approval")
                if permit_hold and snapshot.get("operational_handoff") != "case-actions-v1":
                    # The permit step below already routes this disposition to Finance.
                    continue
                expected = ["receipts"]
                owner = actor.get("employee") or claim.get("next_owner")
                action = "Supply corrected evidence for the identified expense"
                kind = "evidence"
                if permit_hold:
                    kind, expected, owner = "permit", ["claim-updates", "registers"], actor.get("finance") or "Finance"
                    action = "Obtain a scoped Finance eligibility exception or document the hold"
                elif "Unknown category" in reason or "Late filing" in reason:
                    kind = "category" if "Unknown category" in reason else "late-filing"
                    expected, owner = ["claim-updates"], actor.get("finance") or "Finance"
                    action = "Obtain a Finance eligibility disposition for this claim revision and cost"
                elif "FX rate" in reason or "cap" in reason:
                    kind = "fx" if "FX rate" in reason else "cap"
                    expected, owner = ["registers"], actor.get("finance") or "Finance"
                    action = ("Supply the exact Finance rate on the employee payment date" if kind == "fx" else
                              "Confirm the applicable cap for the destination, category, currency and paid date")
                elif "Prior cost obligation" in reason:
                    kind, expected, owner = "prior-cost", ["registers", "claim-updates"], actor.get("finance") or "Finance"
                    action = line["reason"]
                elif "Multiple matching settled merchant" in reason:
                    kind, expected, action = "merchant", ["registers"], "Identify the settled transaction for this cost"
                elif "payment proof missing" in reason:
                    kind, expected, action = "merchant", ["registers"], "Supply settled merchant payment proof"
                elif "before employee payment" in reason:
                    kind, expected, action = "filing", ["claim-updates"], "Provide a valid submission after employee payment"
                elif "Receipt missing" in reason:
                    kind, action = "receipt", "Supply the receipt for this expense"
                item_id = f"claim:{claim_id}:r{revision}:line:{line['cost_id']}"
                if "findings" in line:
                    item_id += ":" + kind
                represented.add(reason)
                item = dict(item_id=item_id, subject_type="claim", subject_id=claim_id,
                                  revision=revision, run_id=run_id, batch_id=batch_id, cost_id=line["cost_id"],
                                  source_ids=source_ids, expected_source_ids=expected, reason=reason,
                                  missing_fact=reason, owner=owner, next_action=action, status="open")
                if snapshot.get("operational_handoff") == "case-actions-v1":
                    if permit_hold:
                        item.update(permit_id=line["permit_id"], permit_finding=line["permit_finding"])
                    item["cost_basis"] = cost_basis(claim, line)
                    item["claim_page"] = line.get("claim_page")
                    update_source = claim.get("update_source") or {}
                    if update_source.get("page") is not None:
                        item["update_page"] = update_source["page"]
                    item["evidence_proof"] = {k: facts.get(k) for k in (
                        "receipt", "merchant", "receipt_id", "receipt_page",
                        "merchant_transaction_ids", "paid_date") if k in facts}
                    cancelled = [cid for cid, finding in line.get("cancellation_findings", {}).items()
                                 if finding["hold_reason"] == reason and not finding.get("disposition_page")]
                    if cancelled:
                        for cid in cancelled:
                            action = f"Provide Finance disposition for {line['cost_id']} under {cid}"
                            items.append(dict(item, item_id=f"{item_id}:{cid}:cancellation", cost_cancellation_id=cid,
                                              owner=actor.get("finance") or "Finance",
                                              next_action=action, expected_source_ids=["claim-updates"]))
                        continue
                items.append(item)
        for role in claim.get("missing_review_roles", []):
            actor = actors.get(claim_id, {})
            owner = actor.get(role)
            if not owner:
                continue
            items.append({
                "item_id": f"claim:{claim_id}:r{revision}:approval:{role}",
                "subject_type": "claim", "subject_id": claim_id,
                "revision": revision, "run_id": run_id, "batch_id": batch_id,
                "source_ids": ["registers"], "expected_source_ids": ["registers"],
                "reason": f"Current {role.replace('_', ' ')} approval missing",
                "missing_fact": f"Approved {role.replace('_', ' ')} decision for claim revision {revision}",
                "owner": owner, "next_action": f"Obtain current {role.replace('_', ' ')} decision",
                "required_role": role, "status": "open",
            })
        returned = claim.get("return_review")
        if returned:
            role = returned["role"]
            actor = actors.get(claim_id, {})
            owner = returned.get("owner") or actor.get(role) or claim.get("next_owner")
            items.append({
                "item_id": f"claim:{claim_id}:r{revision}:return:{returned['decision_id']}",
                "subject_type": "claim", "subject_id": claim_id,
                "revision": revision, "run_id": run_id, "batch_id": batch_id,
                "source_ids": [returned.get("source_id", "registers")],
                "expected_source_ids": (["claim-updates"] if owner == actor.get("employee") else ["registers"]),
                "reason": returned["reason"],
                "missing_fact": returned.get("repair_requested") or returned["reason"],
                "owner": owner,
                "next_action": returned.get("repair_requested") or returned["reason"],
                "decision_id": returned["decision_id"], "required_role": role,
                "status": "open",
            })
        reason = claim.get("reason", "")
        if returned:
            represented.add(reason)
        if claim.get("missing_review_roles") and ("approval" in reason or "decision" in reason):
            represented.add(reason)
        permit = snapshot.get("permit_reviews", {}).get(claim.get("trip_id"), {})
        if (permit.get("finding") and "Permit approval" in reason
                and (snapshot.get("operational_handoff") != "case-actions-v1" or reason not in represented)):
            finding = permit["finding"]
            items.append(dict(item_id=f"claim:{claim_id}:r{revision}:permit:{finding}", subject_type="claim",
                              subject_id=claim_id, revision=revision, run_id=run_id, batch_id=batch_id,
                              source_ids=["registers"], expected_source_ids=["claim-updates"],
                              reason=finding, missing_fact=f"Finance disposition for {permit['permit_id']} ({finding})",
                              owner=actors.get(claim_id, {}).get("finance") or "Finance",
                              next_action="Obtain a scoped Finance eligibility exception or document the hold",
                              status="open"))
            represented.add(reason)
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
    for issue in issue_by_id.values():
        if not issue["record_id"].startswith("permit-review-") or not issue.get("claim_id"):
            continue
        claim = next((item for item in snapshot.get("claims", [])
                      if item["claim_id"] == issue["claim_id"]), None)
        if not claim:
            continue
        items.append(dict(item_id=f"claim:{claim['claim_id']}:r{claim['revision']}:permit-review",
                          subject_type="claim", subject_id=claim["claim_id"],
                          revision=claim["revision"], run_id=run_id, batch_id=batch_id,
                          source_ids=["registers"], expected_source_ids=["registers"],
                          reason=issue["reason"], missing_fact=issue["resolution_needed"],
                          owner="Travel Administration", next_action=issue["resolution_needed"],
                          status="open"))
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


def review_evidence_validator(snapshot, sheets):
    """Build a validator for approval evidence from the current snapshot and retained workbook.

    Evidence fields are item_id, subject_id, revision, source_id, verified,
    decision_id, and role. The referenced decision must be approved for the
    exact claim revision and directory reviewer in both sources.
    """
    decisions = {row["Decision reference"]: row for row in sheets.get("Review ledger", [])}
    packets = {row["Decision reference"]: row for row in sheets.get("Review packets", [])}
    claims = {claim["claim_id"]: claim for claim in snapshot.get("claims", [])}
    people = {row["Employee ID"]: row for row in sheets.get("People", [])}
    trips = {row["Trip reference"]: row for row in sheets.get("Trips", [])}
    roles = {"administration": "Administration reviewer", "budget_owner": "Budget owner",
             "supervisor": "Supervisor", "director": "Director"}

    def validate(record, item):
        role = item.get("required_role")
        decision_id = record.get("decision_id")
        if (not role or role not in roles or record.get("role") != role
                or item.get("decision_id") or item.get("run_id") != snapshot["run_id"]):
            return False
        claim = claims.get(item["subject_id"])
        decision = decisions.get(decision_id)
        packet = packets.get(decision_id)
        if not claim or not decision or not packet:
            return False
        current = [decisions[d] for d in claim["decision_ids"] if d in decisions
                   and role in str(decisions[d]["Review roles"]).splitlines()]
        if not current or sorted(current, key=lambda r: r["Decision time (UTC)"])[-1] != decision:
            return False
        trip = trips.get(claim["trip_id"])
        person = people.get(trip["Employee ID"]) if trip else None
        return bool(person and decision["Subject type"] == "claim"
                    and decision["Subject reference"] == claim["claim_id"]
                    and int(decision["Revision"]) == claim["revision"] == item["revision"]
                    and role in str(decision["Review roles"]).splitlines()
                    and decision["Outcome"] == "approve"
                    and decision["Reviewer"] == person[roles[role]]
                    and decision_id in claim["decision_ids"]
                    and packet["Employee ID"] == person["Employee ID"]
                    and packet["Trip reference"] == claim["trip_id"]
                    and int(packet["Trip revision"]) == claim["trip_revision"])

    return validate
