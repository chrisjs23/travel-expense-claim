"""Read the public policy in Chromium and retain the exact native records for its page tree."""

import hashlib
import json
import re
from datetime import datetime, timezone
from time import monotonic
from urllib.parse import urlsplit


def browser_responses(url):
    """Yield native block data received during an ordinary anonymous page visit."""
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError as exc:
        raise ValueError("Policy browser unavailable. Install the capture dependencies from README.md.") from exc
    responses = []
    host = urlsplit(url).hostname

    def observe(response):
        parts = urlsplit(response.url)
        if (parts.hostname != host or response.request.resource_type not in ("xhr", "fetch")
                or "json" not in response.headers.get("content-type", "")):
            return
        try:
            raw = response.body()
            doc = json.loads(raw)
        except (Error, ValueError):
            return
        if isinstance(doc, dict) and isinstance(doc.get("recordMap"), dict) and doc["recordMap"].get("block"):
            observed = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
            responses.append(dict(body=raw, url=parts.path, observed_at=observed))

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                page = browser.new_page()
                page.on("response", observe)
                page.goto(url, wait_until="domcontentloaded", timeout=30_000)
                cutoff = monotonic() + 20
                while monotonic() < cutoff:
                    if responses:
                        yield responses.pop(0)
                    else:
                        page.wait_for_timeout(200)
                while responses:
                    yield responses.pop(0)
            finally:
                browser.close()
    except Error as exc:
        yield from responses
        raise ValueError(f"Cannot complete browser read of policy: {str(exc).splitlines()[0]}") from exc


def _members(obj):
    """Yield a JSON object's names and literal values without reserializing native records."""
    decoder = json.JSONDecoder()
    ws = re.compile(r"\s*")
    pos = ws.match(obj).end()
    if obj[pos:pos + 1] != "{":
        raise ValueError("Expected a native JSON object")
    pos = ws.match(obj, pos + 1).end()
    while obj[pos:pos + 1] != "}":
        key, pos = decoder.raw_decode(obj, pos)
        pos = ws.match(obj, pos).end()
        if obj[pos:pos + 1] != ":":
            raise ValueError("Missing JSON member value")
        begin = ws.match(obj, pos + 1).end()
        _, pos = decoder.raw_decode(obj, begin)
        yield key, obj[begin:pos]
        pos = ws.match(obj, pos).end()
        if obj[pos:pos + 1] == "}":
            break
        if obj[pos:pos + 1] != ",":
            raise ValueError("Invalid native object")
        pos = ws.match(obj, pos + 1).end()


def _selected(blocks, root):
    todo, seen = [root], set()
    while todo:
        key = todo.pop()
        if key in seen:
            continue
        seen.add(key)
        if key in blocks:
            data = json.loads(blocks[key][0])["value"]["value"]
            if data["id"] != key:
                raise ValueError(f"Policy block identity differs from its key {key}")
            todo.extend(data.get("content", []))
    return seen


def read_policy(url, retained, entry, files, reader=browser_responses):
    match = re.search(r"([0-9a-f]{32})/?$", urlsplit(url).path)
    if not match:
        raise ValueError("Notion page ID missing from interview URL")
    raw_id = match[1]
    page_id = f"{raw_id[:8]}-{raw_id[8:12]}-{raw_id[12:16]}-{raw_id[16:20]}-{raw_id[20:]}"
    entry["locator"] = f"Notion page {page_id} and its linked policy blocks"
    blocks, conflicts = {}, {}
    selected = {page_id}
    pending = True
    # Only records reachable from this exact page are policy evidence. Sibling pages,
    # account directories and analytics supplied to the browser have no place in the run.
    responses = iter(reader(url))
    try:
        for response in responses:
            body = response["body"].decode("utf-8")
            fields = dict(_members(body))
            tables = dict(_members(fields["recordMap"]))
            for key, literal in _members(tables["block"]):
                observed = literal.encode(), response["observed_at"], response["url"]
                if key in blocks and json.loads(blocks[key][0]) != json.loads(literal):
                    conflicts[key] = observed
                else:
                    blocks.setdefault(key, observed)
            selected = _selected(blocks, page_id)
            pending = bool(json.loads(fields.get("cursor", "{}")).get("stack") or json.loads(fields.get("cursors", "[]")))
            if selected <= blocks.keys() and not pending:
                break
    finally:
        if hasattr(responses, "close"):
            responses.close()
        # Preserve usable records even if navigation fails or a continuation is unavailable.
        for key in sorted(selected & blocks.keys()):
            if not re.fullmatch(r"[0-9a-fA-F-]{36}", key):
                raise ValueError("Invalid native policy block ID")
            versions = [blocks[key]] + ([conflicts[key]] if key in conflicts else [])
            for index, (raw, observed, path) in enumerate(versions):
                sid = f"policy-block-{key}" + ("-conflict" if index else "")
                target = retained / f"{sid}.json"
                target.write_bytes(raw)
                version = json.loads(raw)["value"]["value"].get("version")
                files.append(dict(entry, source_id=sid, path=f"retained/{target.name}", sha256=hashlib.sha256(raw).hexdigest(),
                                  status="read", version=str(version) if version is not None else None, observed_at=observed,
                                  locator=f"Native block {key} of page {page_id}", browser_response=path))
    if page_id not in blocks:
        raise ValueError(f"Browser did not receive policy root {page_id}")
    if selected & conflicts.keys():
        raise ValueError("Conflicting versions of a linked policy block during capture")
    missing = sorted(selected - blocks.keys())
    if pending or missing:
        raise ValueError("Incomplete policy continuation or missing linked block: " + ", ".join(missing))
    root = json.loads(blocks[page_id][0])["value"]["value"]
    if root.get("type") != "page" or not root.get("content"):
        raise ValueError("Policy root has no linked sections")
    records = {key: json.loads(blocks[key][0]) for key in sorted(selected)}
    entry.update(observed_at=max(blocks[k][1] for k in selected), version=str(root["version"]) if root.get("version") is not None else None,
                 locator=f"Notion page {page_id}; {len(records)} reachable blocks",
                 pieces=[f"policy-block-{k}" for k in sorted(selected)])
    return json.dumps({"recordMap": {"block": records}, "cursor": {"stack": []}}, ensure_ascii=False).encode()
