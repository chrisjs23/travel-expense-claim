"""Compare international permit decisions with the commitment they authorize."""

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo


def permit_reviews(sheets, batch, source):
    people = {row["Employee ID"]: row for row in sheets["People"]}
    packets = {row["Decision reference"]: row for row in sheets["Review packets"]}
    timezone_local = ZoneInfo(source["case_clock"]["timezone"])
    actor_columns = {"administration": "Administration reviewer", "budget_owner": "Budget owner",
                     "supervisor": "Supervisor", "director": "Director"}
    strict_decisions = any(item["source_id"] == "registers" and
                           "http_last_modified" in item for item in source["files"])
    ledger = [row for row in sheets["Review ledger"] if row["Subject type"] == "permit"
              and row["Arrival batch"] <= batch
              and (strict_decisions or row["Decision time (UTC)"])]
    ledger.sort(key=lambda row: (row["Decision time (UTC)"] is None,
                                 row["Decision time (UTC)"] or datetime.max))
    result = {}
    for trip in sheets["Trips"]:
        if not trip["International"]:
            continue
        person = people[trip["Employee ID"]]
        required = {"administration", "budget_owner", "supervisor"}
        if trip["Estimate (EUR)"] > 1000:
            required.add("director")
        budget_ids = {row["Ledger reference"] for row in sheets["Budget"]
                      if all(row[key] == person[key] for key in ("Department", "Project", "Budget period"))}
        approved = set()
        timely = set()
        decisions = []
        invalid_decisions = []
        evidence = []
        for row in ledger:
            packet = packets.get(row["Decision reference"])
            if (row["Subject reference"] != trip["Permit reference"]
                    or row["Revision"] != trip["Permit revision"]):
                if (strict_decisions and packet
                        and packet.get("Trip reference") == trip["Trip reference"]):
                    invalid_decisions.append(row["Decision reference"])
                continue
            roles = set(str(row["Review roles"] or "").splitlines())
            permitted_roles = (len(roles) == 1 or roles == {"budget_owner", "supervisor"})
            packet_fields = ("Employee ID", "Trip reference", "Trip revision", "Business purpose", "Client",
                             "Schedule coverage", "Alternatives considered", "Permit reference", "Permit revision")
            valid = (packet and roles and permitted_roles and row["Decision time (UTC)"]
                    and all(role in actor_columns and row["Reviewer"] == person[actor_columns[role]]
                            for role in roles)
                    and all(packet[key] == trip[key] for key in packet_fields)
                    and packet["Reviewed estimate (EUR)"] == trip["Estimate (EUR)"]
                    and packet["Policy revision"] == source["source_version"]
                    and source["source_version"] in str(row["Source revisions"]).splitlines()
                    and set(str(packet["Budget record references"] or "").splitlines()) == budget_ids
                    and row["Outcome"] in ("approve", "return", "reject")
                    and (row["Outcome"] == "approve" or bool(str(row["Reason"] or "").strip())))
            if strict_decisions:
                when = row["Decision time (UTC)"]
                if isinstance(when, datetime):
                    local_day = when.replace(tzinfo=timezone.utc).astimezone(timezone_local).date()
                    valid = valid and local_day <= date.fromisoformat(source["case_clock"]["date"])
                else:
                    valid = False
                register = next(item for item in source["files"] if item["source_id"] == "registers")
                revisions = set(str(row["Source revisions"] or "").splitlines())
                valid = valid and (register.get("version") or register.get("business_version")) in revisions
            if not valid:
                invalid_decisions.append(row["Decision reference"])
                if strict_decisions:
                    evidence.append(dict(decision_id=row["Decision reference"],
                                         source_revisions=str(row["Source revisions"] or "").splitlines(),
                                         valid=False))
                continue
            decisions.append(row["Decision reference"])
            if strict_decisions:
                evidence.append(dict(decision_id=row["Decision reference"],
                                     source_revisions=str(row["Source revisions"] or "").splitlines(),
                                     valid=True,
                                     reviewed_permit_estimate_eur=packet["Reviewed estimate (EUR)"],
                                     amount_basis="Permit estimate recorded in the review packet"))
            if row["Outcome"] != "approve":
                approved.difference_update(roles)
                timely.difference_update(roles)
                continue
            approved.update(roles)
            decision_day = row["Decision time (UTC)"].replace(tzinfo=timezone.utc).astimezone(timezone_local).date()
            commitment = trip["First commitment date"]
            if not commitment or decision_day < commitment.date():
                timely.update(roles)
        finding = None
        if not required <= approved:
            finding = "permit_unapproved"
        elif not required <= timely:
            finding = "late_permit"
        elif invalid_decisions:
            finding = "permit_unapproved"
        result[trip["Trip reference"]] = dict(permit_id=trip["Permit reference"],
            trip_revision=int(trip["Trip revision"]), permit_revision=int(trip["Permit revision"]),
            decision_ids=decisions, finding=finding)
        if strict_decisions:
            result[trip["Trip reference"]]["invalid_decision_ids"] = invalid_decisions
            result[trip["Trip reference"]]["decision_evidence"] = evidence
    return result


def apply_permit_review(claim, reviews):
    review = reviews.get(claim["trip_id"])
    if not review or not review["finding"] or claim["status"] in ("rejected", "withdrawn"):
        return
    finding = review["finding"]
    exception = claim.get("finance_exception") or {}
    covered = str(exception.get("covered_issues") or "").lower().replace(" ", "_")
    affected = {line["cost_id"] for line in claim["lines"] if line["allowed_cents"] != 0}
    if finding in covered and affected == {exception.get("cost_id")}:
        return
    reason = ("Permit approval missing or invalid" if finding == "permit_unapproved"
              else "Permit approval not established before first commitment")
    claim["reason"] = claim["reason"] + ". " + reason if claim["status"] == "held" else reason
    claim.update(status="held", next_owner="Travel Administration")
