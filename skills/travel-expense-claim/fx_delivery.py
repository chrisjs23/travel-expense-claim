"""Read one retained supplemental FX record at its declared arrival boundary."""

import hashlib
import json
import re
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation


def parse_delivery(payload, batch, manifest):
    doc = json.loads(payload, parse_float=Decimal)
    if not isinstance(doc, dict) or doc.get("source_kind") not in ("finance-export", "test-fixture"):
        raise ValueError("Identify the FX delivery as a Finance export or a test fixture")
    if type(doc.get("arrival_batch")) is not int or doc["arrival_batch"] != batch or batch < 5:
        raise ValueError("FX delivery must identify its actual supplemental arrival batch")
    workbook = next(x for x in manifest["files"] if x["source_id"] == "registers")
    if not workbook.get("business_version") or doc.get("register_version") != workbook["business_version"]:
        raise ValueError("FX delivery register version differs from the retained register set")
    if not isinstance(doc.get("source_locator"), str) or not doc["source_locator"].strip():
        raise ValueError("FX delivery needs its source locator")
    row = doc.get("rate")
    if not isinstance(row, dict) or set(row) != {"Rate reference", "Rate date", "Currency", "EUR per currency unit"}:
        raise ValueError("Expected one row with the four native FX columns")
    if not isinstance(row["Rate reference"], str) or not row["Rate reference"].strip():
        raise ValueError("Missing FX record reference")
    if not re.fullmatch("[A-Z]{3}", str(row["Currency"])):
        raise ValueError("Invalid FX currency")
    try:
        day = date.fromisoformat(row["Rate date"])
        rate = Decimal(str(row["EUR per currency unit"]))
    except (ValueError, TypeError, InvalidOperation) as exc:
        raise ValueError("Invalid FX date or decimal rate") from exc
    if day > date.fromisoformat(manifest["case_clock"]["date"]) or not rate.is_finite() or rate <= 0:
        raise ValueError("FX rate must be positive and available by the case date")
    if row["Currency"] == "EUR" and rate != 1:
        raise ValueError("A euro must convert to one euro")
    return doc["source_kind"], dict(row, **{"Rate date": datetime.combine(day, time()), "EUR per currency unit": rate})


def rate_binding(payload, batch, manifest):
    kind, row = parse_delivery(payload, batch, manifest)
    return dict(path=f"replies/batch-{batch}.json", sha256=hashlib.sha256(payload).hexdigest(),
                source_kind=kind), row


def read_bound_rate(run, snapshot, manifest):
    batch = int(snapshot["batch_id"].removeprefix("batch-"))
    path = run / "replies" / f"batch-{batch}.json"
    if path.is_symlink() or path.parent.is_symlink():
        raise ValueError("FX evidence must be retained inside the run")
    binding, row = rate_binding(path.read_bytes(), batch, manifest)
    if snapshot.get("fx_delivery") != binding:
        raise ValueError(f"FX delivery binding differs in batch {batch}")
    return row


def merge_rate(sheets, rate):
    """An exact redelivery is idempotent. A conflicting ID or valuation is ambiguous."""
    matches = [r for r in sheets["FX"] if r["Rate reference"] == rate["Rate reference"] or
               (r["Currency"], r["Rate date"]) == (rate["Currency"], rate["Rate date"])]
    if not matches:
        sheets["FX"].append(rate)
    elif len(matches) != 1 or any(matches[0][k] != rate[k] for k in ("Rate reference", "Currency", "Rate date")) or (
            Decimal(str(matches[0]["EUR per currency unit"])) != rate["EUR per currency unit"]):
        raise ValueError("Conflicting FX record reference or currency/date valuation")
