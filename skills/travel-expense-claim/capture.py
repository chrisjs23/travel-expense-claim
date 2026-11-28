"""Capture the five interview-supplied native locations without substituting old data."""

import argparse
import hashlib
import io
import json
import re
import urllib.error
import urllib.request
import zipfile
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

from source_inventory import inventory


INTERVIEW = Path("interviews/project-d-travel-expense-claim-interview2.md")
SOURCES = (
    ("policy", "Travel Reimbursement Policy", "notion", "policy.json"),
    ("initial-claims", "Initial Claim Binder", "pdf", "initial-claims.pdf"),
    ("claim-updates", "Claim Updates Binder", "pdf", "claim-updates.pdf"),
    ("receipts", "Receipt Binder", "pdf", "receipts.pdf"),
    ("registers", "Travel Registers Workbook", "xlsx", "registers.xlsx"),
)


def workbook_business_version(path: Path):
    """Return a shared explicit row-2 business label across every worksheet."""
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    with zipfile.ZipFile(path) as workbook:
        names = workbook.namelist()
        shared = []
        if "xl/sharedStrings.xml" in names:
            root = ET.fromstring(workbook.read("xl/sharedStrings.xml"))
            shared = ["".join(node.itertext()) for node in root.findall(f"{ns}si")]
        if "xl/workbook.xml" not in names or "xl/_rels/workbook.xml.rels" not in names:
            return None
        book = ET.fromstring(workbook.read("xl/workbook.xml"))
        relations = ET.fromstring(workbook.read("xl/_rels/workbook.xml.rels"))
        rel_ns = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
        targets = {r.get("Id"): r.get("Target", "") for r in relations
                   if r.get("Type") == rel_ns + "/worksheet" and not r.get("TargetMode")}
        sheets = []
        for tab in book.findall(f"{ns}sheets/{ns}sheet"):
            target = targets.get(tab.get(f"{{{rel_ns}}}id"), "")
            name = target.lstrip("/") if target.startswith("/") else f"xl/{target}"
            if name not in names or name in sheets:
                return None
            sheets.append(name)
        if not sheets:
            return None
        labels = []
        for name in sheets:
            root = ET.fromstring(workbook.read(name))
            row = root.find(f".//{ns}row[@r='2']")
            values = []
            if row is not None:
                for cell in row.findall(f"{ns}c"):
                    value = cell.find(f"{ns}v")
                    if cell.get("t") == "inlineStr":
                        inline = cell.find(f"{ns}is")
                        raw = "".join(inline.itertext()) if inline is not None else ""
                    elif value is None:
                        continue
                    else:
                        raw = value.text or ""
                    if cell.get("t") == "s":
                        try:
                            string_index = int(raw)
                            if string_index < 0:
                                continue
                            raw = shared[string_index]
                        except (ValueError, IndexError):
                            continue
                    values.append(raw.strip())
            found = [match.group(1) for value in values
                     if (match := re.fullmatch(r"Synthetic business records\. (SRC-[A-Z]-\d+)\.", value))]
            if len(found) != 1:
                return None
            labels.append(found[0])
        return labels[0] if len(set(labels)) == 1 else None


def source_links(interview):
    text = interview.read_text(encoding="utf-8")
    links = dict(re.findall(r"\[([^\]]+)\]\((https?://[^)]+)\)", text))
    return {source_id: links.get(label) for source_id, label, _, _ in SOURCES}


def export_url(source_id, native_url):
    if source_id == "policy":
        return "https://www.notion.so/api/v3/loadPageChunk"
    if source_id == "registers":
        sheet_id = re.search(r"/spreadsheets/d/([^/]+)", native_url).group(1)
        return f"https://docs.google.com/spreadsheets/d/{sheet_id}/export?format=xlsx"
    file_id = re.search(r"/file/d/([^/]+)", native_url).group(1)
    return f"https://drive.google.com/uc?export=download&id={file_id}"


def read_policy_chunks(data, request, opener, retained, entry, files):
    """Keep each original response when the API divides a page into chunks."""
    first = json.loads(data)
    if not first.get("cursor", {}).get("stack"):
        return data
    merged = {}
    seen = set()
    number = 0
    while True:
        raw = retained / f"policy-chunk-{number}.json"
        raw.write_bytes(data)
        files.append(dict(entry, source_id=f"policy-chunk-{number}", status="read",
                          path=f"retained/{raw.name}", sha256=hashlib.sha256(data).hexdigest(),
                          locator=f"Notion response chunk {number}"))
        chunk = json.loads(data)
        for table, records in chunk["recordMap"].items():
            if not isinstance(records, dict):
                if table in merged and merged[table] != records:
                    raise ValueError(f"Policy metadata changed in chunk {number}")
                merged[table] = records
                continue
            combined = merged.setdefault(table, {})
            if any(k in combined and combined[k] != v for k, v in records.items()):
                raise ValueError(f"Conflicting policy records in chunk {number}")
            combined.update(records)
        cursor = chunk.get("cursor")
        if not isinstance(cursor, dict) or "stack" not in cursor:
            raise ValueError(f"Missing policy cursor in chunk {number}")
        if not cursor["stack"]:
            return json.dumps(dict(first, recordMap=merged, cursor=cursor), ensure_ascii=False).encode()
        token = json.dumps(cursor, sort_keys=True)
        if token in seen:
            raise ValueError(f"Repeated policy cursor in chunk {number}")
        seen.add(token)
        number += 1
        body = dict(json.loads(request.data), cursor=cursor, chunkNumber=number)
        following = urllib.request.Request(request.full_url, data=json.dumps(body).encode(), headers=request.headers)
        try:
            with opener(following, timeout=30) as response:
                data = response.read()
        except (OSError, ValueError) as exc:
            entry["locator"] = f"Notion continuation chunk {number} required for complete policy"
            raise ValueError(f"Policy continuation chunk {number} unavailable: {exc}") from exc


def capture(run_id, root, interview=INTERVIEW, opener=urllib.request.urlopen, now=None):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", run_id):
        raise ValueError("run ID must contain only letters, digits, underscores or hyphens")
    run = root / "artifacts" / "runs" / run_id
    run.mkdir(parents=True, exist_ok=False)
    retained = run / "retained"
    retained.mkdir()
    links = source_links(interview)
    files = []
    gaps = []
    case_clock = None
    source_version = None
    for source_id, label, kind, filename in SOURCES:
        observed = (now or datetime.now(timezone.utc)).isoformat().replace("+00:00", "Z")
        url = links[source_id]
        entry = dict(source_id=source_id, path=None, sha256=None, status="unavailable",
                     error=None, url=url, locator="whole document / all pages or tabs",
                     observed_at=observed, version=None)
        if kind == "xlsx":
            entry.update(http_last_modified=None, http_etag=None)
        try:
            if not url:
                raise ValueError(f"Interview has no {label} link")
            page_id = None
            body = None
            if source_id == "policy":
                match = re.search(r"([0-9a-f]{32})$", url)
                if not match:
                    raise ValueError("Notion page ID missing")
                raw_id = match.group(1)
                page_id = f"{raw_id[:8]}-{raw_id[8:12]}-{raw_id[12:16]}-{raw_id[16:20]}-{raw_id[20:]}"
                body = json.dumps(dict(pageId=page_id, limit=100, cursor={"stack": []},
                                       chunkNumber=0, verticalColumns=False)).encode()
            request = urllib.request.Request(export_url(source_id, url), data=body,
                                             headers={"User-Agent": "TravelClaimCapture/1",
                                                      "Content-Type": "application/json"} if body else
                                             {"User-Agent": "TravelClaimCapture/1"})
            with opener(request, timeout=30) as response:
                data = response.read()
                headers = response.info()
            valid = (data.startswith(b"%PDF-") and data.rstrip().endswith(b"%%EOF")
                     if kind == "pdf" else
                     data.startswith(b"PK\x03\x04") and zipfile.is_zipfile(io.BytesIO(data))
                     if kind == "xlsx" else
                     False)
            if kind == "notion":
                data = read_policy_chunks(data, request, opener, retained, entry, files)
                document = json.loads(data)
                blocks = document["recordMap"]["block"]
                root_block = blocks[page_id]["value"]["value"]
                valid = (not document.get("cursor", {}).get("stack")
                         and bool(root_block.get("properties", {}).get("title")))
            if not valid:
                raise ValueError(f"Response does not contain a recognizable {kind} document")
            path = retained / filename
            path.write_bytes(data)
            entry.update(path=str(path.relative_to(run)), sha256=hashlib.sha256(data).hexdigest(),
                         status="read", version=headers.get("ETag") or headers.get("Last-Modified"))
            if kind == "notion":
                entry["version"] = str(root_block["version"]) if root_block.get("version") is not None else None
                entry["locator"] = f"page {page_id}; {len(blocks)} blocks"
                title = str(root_block.get("properties", {}).get("title", ""))
                version_match = re.search(r"POL-\d{4}\.\d+", title)
                source_version = version_match.group(0) if version_match else None
                clock_match = re.search(r"Case clock: (\d{4}-\d{2}-\d{2}), (Europe/[A-Za-z_]+)", str(document))
                case_clock = dict(date=clock_match.group(1), timezone=clock_match.group(2)) if clock_match else None
            if kind == "xlsx":
                entry.update(http_last_modified=headers.get("Last-Modified"), http_etag=headers.get("ETag"), version=None)
                try:
                    business_version = workbook_business_version(path)
                except (ET.ParseError, zipfile.BadZipFile):
                    business_version = None
                if business_version is not None:
                    entry["version"] = entry["business_version"] = business_version
                else:
                    gaps.append(dict(source_id=source_id, scope="workbook business revision",
                                     reason="Cannot verify one explicit revision across all declared tabs",
                                     owner="Travel Administration / source owner"))
                with zipfile.ZipFile(io.BytesIO(data)) as workbook:
                    tabs = [name for name in workbook.namelist()
                            if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", name)]
                    entry["locator"] = f"workbook; {len(tabs)} worksheet XML files"
            if kind == "pdf":
                pages = len(re.findall(rb"/Type\s*/Page\b", data))
                entry["locator"] = f"PDF; {pages} page objects"
            try:
                details = inventory(source_id, path)
                if kind == "notion" and details[0] != "POL-2026.2":
                    raise ValueError(f"Unsupported policy revision {details[0]}")
                if kind == "xlsx" and entry["version"] != "SRC-D-3":
                    raise ValueError("Workbook revision is missing or incompatible")
            except Exception as exc:
                # Preserve readable bytes, and identify the unverified portion at the same URL.
                locator = f"Required {label} content: {exc}"
                files.append(dict(entry, source_id=f"{source_id}-coverage", locator=locator,
                                  status="unavailable", path=None, sha256=None, version=None, error=str(exc)))
                gaps.append(dict(source_id=source_id, scope=locator, reason=str(exc),
                                 owner="Travel Administration / source owner"))
            if entry["version"] is None:
                gaps.append(dict(source_id=source_id, scope="native revision/version metadata",
                                 reason="No ETag or Last-Modified header; content hash retained",
                                 owner="Travel Administration / source owner"))
        except (ValueError, KeyError, AttributeError, urllib.error.URLError,
                TimeoutError, OSError, json.JSONDecodeError) as exc:
            entry.update(status="unavailable", path=None, sha256=None, version=None, error=str(exc))
            gaps.append(dict(source_id=source_id, scope="entire native document",
                             reason=str(exc), owner="Travel Administration / facilitator"))
        files.append(entry)
    if case_clock is None:
        gaps.append(dict(source_id="policy", scope="case clock",
                         reason="Could not verify case clock in native policy",
                         owner="Travel Administration / facilitator"))
    manifest = dict(run_id=run_id, source_version=source_version,
                    case_clock=case_clock, files=files)
    (run / "sources.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
                                      encoding="utf-8")
    (run / "capture-gaps.json").write_text(json.dumps(gaps, indent=2) + "\n", encoding="utf-8")
    return manifest, gaps


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    parser.add_argument("--root", type=Path, default=Path("."))
    args = parser.parse_args()
    manifest, gaps = capture(args.run_id, args.root, args.root / INTERVIEW)
    print(json.dumps({"run_id": args.run_id, "read": sum(f["status"] == "read" for f in manifest["files"]),
                      "unavailable": sum(f["status"] != "read" for f in manifest["files"]),
                      "gaps": len(gaps)}))


if __name__ == "__main__":
    main()
