"""Inventory the native records needed by this policy and workbook reader."""

import json
import re
from datetime import date
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from zoneinfo import ZoneInfo

from openpyxl import load_workbook
from pypdf import PdfReader

SOURCES = {"policy", "registers", "initial-claims", "claim-updates", "receipts"}
# The adapter reads the named fields. Extra tabs and optional columns may coexist.
REQUIRED_COLUMNS = {
    "People": "Employee ID|Department|Project|Budget period|Payee ID|Administration reviewer|Budget owner|Supervisor|Director|Finance officer",
    "Trips": "Trip reference|Employee ID|Destination|International|Start date|End date|First commitment date|Estimate (EUR)|Business purpose|Client|Schedule coverage|Alternatives considered|Permit reference|Trip revision|Permit revision",
    "Merchant payments": "Transaction reference|Expense reference|Employee ID|Trip reference|Currency|Gross amount|Paid date|Payment status|Receipt reference",
    "FX": "Rate reference|Rate date|Currency|EUR per currency unit",
    "Caps": "Cap reference|Destination|Category|Currency|Effective from|Effective to|Amount per unit",
    "Budget": "Ledger reference|Department|Project|Budget period|Entry type|Obligation reference|Allocation or commitment (EUR)|Settled (EUR)|Refunded (EUR)",
    "Review ledger": "Decision reference|Arrival batch|Subject type|Subject reference|Revision|Review roles|Reviewer|Outcome|Reason|Repair requested|Source revisions|Affected fields|Decision time (UTC)",
    "Review packets": "Decision reference|Employee ID|Trip reference|Business purpose|Client|Schedule coverage|Alternatives considered|Permit reference|Expense references|Policy revision|Budget record references|Reviewed estimate (EUR)|Budget owner position|Trip revision|Permit revision|Travel cancellation references",
    "Finance activity": "Activity reference|Arrival batch|Activity type|Request reference|Claim reference|Finance officer|Payee ID|Currency|Amount (EUR)|Original activity reference|Obligation (EUR)|Reason|Activity time (UTC)",
    "Travel cancellations": "Cancellation activity reference|Cancellation reference|Action|Cancelled subject|Trip reference|Trip revision|Permit reference|Permit revision|Initiation activity reference|Acting employee or supervisor|Activity time (UTC)|Effective time (UTC)|Arrival batch|Business reason",
}


def source_index(manifest):
    entries = manifest["files"]
    sources = {item["source_id"]: item for item in entries}
    if len(sources) != len(entries) or not SOURCES <= sources.keys():
        raise ValueError("Missing or duplicate native source IDs")
    urls = {sources[k]["url"] for k in SOURCES}
    if len(urls) != 5 or any(s["url"] not in urls for s in entries):
        raise ValueError("Manifest pieces must cover the five native locations")
    return sources


def policy_details(doc):
    blocks = doc["recordMap"]["block"]
    pages = [b for item in blocks.values() if (b := item.get("value", {}).get("value", {})).get("type") == "page"]
    if len(pages) != 1 or doc.get("cursor", {}).get("stack"):
        raise ValueError("Policy root or continuation is missing")
    page, = pages
    todo, seen = [page["id"]], set()
    paragraphs = []
    while todo:
        key = todo.pop()
        if key in seen:
            continue
        seen.add(key)
        block = blocks.get(key, {}).get("value", {}).get("value")
        if not block:
            raise ValueError(f"Missing policy section {key}")
        todo.extend(block.get("content", []))
        paragraphs.append(str(block.get("properties", {}).get("title", "")))
    title = str(page["properties"]["title"])
    version = re.search(r'\bPOL-\d{4}\.\d+\b', title)
    clock = re.search(r'Case clock: (\d{4}-\d{2}-\d{2}), ([\w/+-]+)', ' '.join(paragraphs))
    if not version or not clock:
        raise ValueError("Policy version or case clock unavailable")
    date.fromisoformat(clock[1])
    ZoneInfo(clock[2])
    return version[0], {"date": clock[1], "timezone": clock[2]}


@lru_cache(maxsize=30)
def _inventory(kind, resolved, digest):
    path = Path(resolved)
    if kind == "policy":
        return policy_details(json.loads(path.read_bytes()))
    if kind == "registers":
        workbook = load_workbook(path, read_only=True, data_only=True)
        try:
            missing = REQUIRED_COLUMNS.keys() - set(workbook.sheetnames)
            if missing:
                raise ValueError("Missing worksheets: " + ", ".join(sorted(missing)))
            for tab, columns in REQUIRED_COLUMNS.items():
                rows = workbook[tab].iter_rows(min_row=5, max_row=6, values_only=True)
                header, first = next(rows, ()), next(rows, ())
                absent = set(columns.split("|")) - set(header)
                if absent:
                    raise ValueError(f"Missing columns on {tab}: " + ", ".join(sorted(absent)))
                if not any(first):
                    raise ValueError(f"Missing headers or records on worksheet {tab}")
        finally:
            workbook.close()
        return
    pages = PdfReader(path).pages
    if not pages:
        raise ValueError("PDF contains no pages")
    for number, page in enumerate(pages, 1):
        text = page.extract_text() or ""
        label = re.search(r'\b(SRC-[A-Z]-\d+) Page (\d+) of (\d+)\b', text)
        record = "Receipt reference:" if kind == "receipts" else "Claim reference:"
        if not label or int(label[2]) != number or int(label[3]) != len(pages) or record not in text:
            raise ValueError(f"{kind} page {number}: printed page inventory or native record missing")
        if label[1] != "SRC-D-3":
            raise ValueError(f"Unsupported binder revision {label[1]} on page {number}")


def inventory(kind, path):
    # Bind caching to content; a changed file or changed manifest is rechecked.
    return _inventory(kind, str(path.resolve()), sha256(path.read_bytes()).hexdigest())
