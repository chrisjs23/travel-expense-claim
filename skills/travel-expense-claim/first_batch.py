"""Seal a source-bound batch-1 intake snapshot pending full business review."""

import argparse
import hashlib
import json
import re
from pathlib import Path

from snapshot_chain import business_layout, intake_path
from verify_capture import require_compatible
from pypdf import PdfReader
from jsonschema import Draft202012Validator


FIELDS = ("Claim reference", "Revision", "Arrival batch", "Employee",
          "Trip reference", "Trip revision", "Submitted date", "Status")


def field(text, label):
    match = re.search(rf"^{re.escape(label)}:\s*(.+)$", text, re.MULTILINE)
    if not match:
        raise ValueError(f"Missing {label}")
    return match.group(1).strip()


def first_batch(root, run_id, *, authorized_balances=True, local_proposals=True, full_revision_review=True,
                case_queue=True, cost_scoped=True, arrival_rules=True, request_bound=True, case_actions=True):
    run = root / "artifacts" / "runs" / run_id
    manifest_path = run / "sources.json"
    manifest_bytes = manifest_path.read_bytes()
    manifest = json.loads(manifest_bytes)
    if business_layout(manifest):
        require_compatible(run, manifest)
    source = next(item for item in manifest["files"] if item["source_id"] == "initial-claims")
    if source["status"] != "read":
        raise ValueError("Initial claims binder unavailable")
    pdf_path = run / source["path"]
    if hashlib.sha256(pdf_path.read_bytes()).hexdigest() != source["sha256"]:
        raise ValueError("Initial claims binder hash mismatch")
    claims = []
    seen = set()
    for page_number, page in enumerate(PdfReader(pdf_path).pages, 1):
        text = page.extract_text() or ""
        values = {name: field(text, name) for name in FIELDS}
        if values["Arrival batch"] != "1":
            raise ValueError(f"Unexpected batch on page {page_number}")
        if values["Status"] not in ("submitted", "withdrawn"):
            raise ValueError(f"Unexpected claim status on page {page_number}")
        claim_id = values["Claim reference"]
        if claim_id in seen:
            raise ValueError(f"Duplicate claim {claim_id}")
        seen.add(claim_id)
        costs = re.findall(r"^\d+\s+(COST-\S+)\s+(R-\S+)\s+\d{4}-\d{2}-\d{2}\s+\S+\s+[A-Z]{3}$",
                           text, re.MULTILINE)
        if not costs:
            raise ValueError(f"No expense lines on page {page_number}")
        lines = [dict(cost_id=cost_id, source_ids=["initial-claims"],
                      status="unresolved", allowed_cents=None,
                      reason="Intake only; evidence and policy review pending")
                 for cost_id, _receipt_id in costs]
        claims.append(dict(claim_id=claim_id, revision=int(values["Revision"]),
                           trip_id=values["Trip reference"],
                           trip_revision=int(values["Trip revision"]),
                           status="withdrawn" if values["Status"] == "withdrawn" else "pending",
                           lines=lines,
                           allowed_cents=None, paid_cents=0, balance_cents=None,
                           decision_ids=[], next_owner="Travel Administration",
                           reason=(f"Withdrawn in Initial Claim Binder page {page_number}"
                                   if values["Status"] == "withdrawn" else
                                   f"Intake from Initial Claim Binder page {page_number}; "
                                   "administrative and monetary review pending")))
    snapshot = dict(schema_version="travel-claim-snapshot/2", run_id=run_id,
                    batch_id="batch-1-intake", predecessor=None,
                    source_binding=dict(path="../sources.json",
                                        sha256=hashlib.sha256(manifest_bytes).hexdigest()),
                    claims=claims, requests=[], travel_cancellations=[],
                    admitted_event_ids=[], issues=[])
    if arrival_rules and cost_scoped and local_proposals and full_revision_review and business_layout(manifest):
        snapshot["admission_rules"] = "arrival-v1"
        if request_bound:
            snapshot["cancellation_reconciliation"] = "request-bound"
            if case_queue and case_actions:
                snapshot["operational_handoff"] = "case-actions-v1"
    if cost_scoped:
        snapshot["line_eligibility"] = "cost-scoped"
    if local_proposals:
        snapshot["payment_proposals"] = []
    if authorized_balances:
        snapshot["balance_basis"] = "current-authorization"
    if full_revision_review:
        snapshot["revision_review"] = "full"
    if case_queue:
        snapshot["repair_queue_view"] = "cases"
    schema = json.loads((root / "snapshot.schema.json").read_text())
    Draft202012Validator(schema).validate(snapshot)
    output = intake_path(run, manifest)
    output.parent.mkdir(exist_ok=True)
    data = (json.dumps(snapshot, indent=2, ensure_ascii=False) + "\n").encode()
    with output.open("xb") as file:
        file.write(data)
    return output, len(claims), sum(len(claim["lines"]) for claim in claims)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    parser.add_argument("--root", type=Path, default=Path("."))
    args = parser.parse_args()
    output, claims, lines = first_batch(args.root, args.run_id)
    print(f"Sealed {output} with {claims} claims and {lines} unresolved cost lines")
