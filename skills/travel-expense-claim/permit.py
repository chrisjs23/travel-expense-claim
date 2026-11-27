"""Compare international permit decisions with the commitment they authorize."""

from datetime import timezone
from zoneinfo import ZoneInfo


def permit_reviews(sheets, batch, source):
    people = {row["Employee ID"]: row for row in sheets["People"]}
    packets = {row["Decision reference"]: row for row in sheets["Review packets"]}
    timezone_local = ZoneInfo(source["case_clock"]["timezone"])
    actor_columns = {"administration": "Administration reviewer", "budget_owner": "Budget owner",
                     "supervisor": "Supervisor", "director": "Director"}
    ledger = sorted((row for row in sheets["Review ledger"] if row["Subject type"] == "permit"
                     and row["Arrival batch"] <= batch and row["Decision time (UTC)"]),
                    key=lambda row: row["Decision time (UTC)"])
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
        for row in ledger:
            if (row["Subject reference"] != trip["Permit reference"]
                    or row["Revision"] != trip["Permit revision"]):
                continue
            packet = packets.get(row["Decision reference"])
            roles = set(str(row["Review roles"] or "").splitlines())
            if not (packet and roles and row["Decision time (UTC)"]
                    and all(role in actor_columns and row["Reviewer"] == person[actor_columns[role]]
                            for role in roles)
                    and all(packet[key] == trip[key] for key in ("Employee ID", "Trip reference",
                            "Trip revision", "Permit reference", "Permit revision"))
                    and packet["Reviewed estimate (EUR)"] == trip["Estimate (EUR)"]
                    and packet["Policy revision"] == source["source_version"]
                    and source["source_version"] in str(row["Source revisions"]).splitlines()
                    and set(str(packet["Budget record references"]).splitlines()) == budget_ids):
                continue
            decisions.append(row["Decision reference"])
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
        result[trip["Trip reference"]] = dict(permit_id=trip["Permit reference"],
            trip_revision=int(trip["Trip revision"]), permit_revision=int(trip["Permit revision"]),
            decision_ids=decisions, finding=finding)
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
