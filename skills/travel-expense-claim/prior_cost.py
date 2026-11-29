"""Check a repeated cost against its accepted proposal and confirmed net settlement."""


def _settled_cost(proposal, request, net_paid, finding, update):
    costs = proposal.get("cost_amounts_cents", {})
    cost_amount = costs.get(finding["cost_id"])
    return (request is not None and proposal["claim_id"] in update["related_earlier_claims"]
            and proposal.get("employee_id") == update["employee_id"]
            and (proposal["trip_id"], proposal["trip_revision"]) == (update["trip_id"], update["trip_revision"])
            and proposal["currency"] == "EUR" and proposal["payee"]
            and all(request.get(key) == proposal[key] for key in
                    ("request_id", "claim_id", "revision", "amount_cents", "currency", "payee", "decision_ids"))
            and request["status"] == "settled"
            and net_paid == proposal["amount_cents"] == sum(costs.values())
            and finding["status"] == "supported" and cost_amount is not None
            and finding["allowed_cents"] == cost_amount)


def apply_prior_cost(finding, update, proposals, requests, net_paid_by_request):
    cost = finding["cost_id"]
    candidates = [p for p in proposals if p["claim_id"] != update["claim_id"]
                  and p["status"] == "accepted" and cost in p["cost_ids"]]
    if not candidates:
        return finding
    if len(candidates) == 1:
        proposal = candidates[0]
        request_id = proposal["request_id"]
        net_paid = net_paid_by_request.get(request_id, 0)
        if _settled_cost(proposal, requests.get(request_id), net_paid, finding, update):
            finding.update(status="excluded", allowed_cents=0, prior_request_id=request_id,
                           prior_claim_id=proposal["claim_id"], prior_cost_amount_cents=proposal["cost_amounts_cents"][cost],
                           prior_net_paid_cents=net_paid,
                           reason=f"Prepaid cost settled under {request_id} on {proposal['claim_id']}")
            return finding

    ids = sorted(p["request_id"] for p in candidates)
    findings = [*finding["findings"], "Prior cost obligation requires Finance reconciliation for " + ", ".join(ids)]
    finding.update(status="unresolved", allowed_cents=None, owner="Finance", prior_request_candidates=ids,
                   findings=findings, reason="; ".join(findings))
    return finding
