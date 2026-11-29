import importlib.util
import json
import io
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from zipfile import ZipFile


SPEC = importlib.util.spec_from_file_location(
    "capture", Path(__file__).parents[1] / "skills/travel-expense-claim/capture.py")
capture = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(capture)


class Response:
    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def read(self):
        return self.body

    def info(self):
        return {"ETag": '"source-revision"'}


class CaptureTest(unittest.TestCase):
    def test_interview_links_match_the_five_retained_native_locations(self):
        root = Path(__file__).resolve().parents[1]
        manifest_path = root / "artifacts/runs/run-20261127-stage6-final-replay/sources.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(capture.source_links(root / capture.INTERVIEW),
                         {item["source_id"]: item["url"] for item in manifest["files"]})

    def test_all_five_attempted_and_failures_do_not_stop_capture(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            interview = root / capture.INTERVIEW
            interview.parent.mkdir()
            interview.write_text("\n".join(
                f"[{label}](https://example.org/{'spreadsheets/d/' if kind == 'xlsx' else 'file/d/'}"
                f"{'3d80b700541e81ed93ebd386abc1dcb0' if kind == 'notion' else 'x'}"
                f"{'' if kind == 'notion' else '/view'})"
                for _, label, kind, _ in capture.SOURCES))
            calls = []

            def opener(request, timeout):
                calls.append(request.full_url)
                if len(calls) == 2:
                    raise OSError("test access denied")
                if len(calls) == 1:
                    return Response(b"<html>preview only</html>")
                if len(calls) == 3:
                    return Response(b"%PDF-1.4\n%%EOF")
                output = io.BytesIO()
                with ZipFile(output, "w") as workbook:
                    workbook.writestr("xl/worksheets/sheet1.xml", "<worksheet/>")
                return Response(output.getvalue())

            manifest, gaps = capture.capture("run-1", root, interview, opener,
                                              datetime(2026, 11, 27, tzinfo=timezone.utc),
                                              browser_reader=lambda url: [])
            self.assertEqual(len(calls), 4)
            canonical = [f for f in manifest["files"] if f["source_id"] in {x[0] for x in capture.SOURCES}]
            self.assertEqual([f["status"] for f in canonical],
                             ["unavailable", "unavailable", "unavailable", "read", "read"])
            # No same-site policy responses were observed; accessible PDFs remain independently usable.
            for kind in ("receipts", "registers"):
                partial = next(f for f in manifest["files"] if f["source_id"] == f"{kind}-coverage")
                self.assertEqual((partial["status"], partial["path"], partial["sha256"]), ("unavailable", None, None))
            self.assertIn("workbook business revision", {gap["scope"] for gap in gaps})
            self.assertIsNone(canonical[1]["path"])
            for item in manifest["files"]:
                if item["status"] == "read":
                    body = (root / "artifacts/runs/run-1" / item["path"]).read_bytes()
                    self.assertEqual(len(item["sha256"]), 64)
                    self.assertTrue(body)
            self.assertEqual(json.loads((root / "artifacts/runs/run-1/sources.json").read_text()),
                             manifest)
            with self.assertRaises(FileExistsError):
                capture.capture("run-1", root, interview, opener)


if __name__ == "__main__":
    unittest.main()


def test_missing_policy_continuation_preserves_the_first_native_piece(tmp_path):
    from verify_capture import replay_capture

    root = Path(__file__).resolve().parents[1]
    interview = root / capture.INTERVIEW
    original = root / "artifacts/runs/run-20261128-repair-cases/retained"
    documents = {label: (original / name).read_bytes() for label, _, _, name in capture.SOURCES}
    first = json.loads(documents["policy"])
    first["cursor"] = {"stack": [{"next": "continuation"}]}
    raw = json.dumps(first).encode()
    urls = {capture.export_url(sid, url): sid for sid, url in capture.source_links(interview).items() if sid != "policy"}

    def opener(request, timeout):
        return Response(documents[urls[request.full_url]])

    manifest, gaps = capture.capture("partial", tmp_path, interview, opener,
        browser_reader=lambda url: [dict(body=raw, url=url, observed_at="2026-11-27T00:00:00Z")])
    run = tmp_path / "artifacts/runs/partial"
    pieces = {x["source_id"]: x for x in manifest["files"]}
    root_id = "3d80b700-541e-81ed-93eb-d386abc1dcb0"
    root_record = (run / pieces[f"policy-block-{root_id}"]["path"]).read_bytes()
    assert root_record == json.dumps(first["recordMap"]["block"][root_id]).encode()
    assert pieces["policy"]["status"] == "unavailable"
    assert all(pieces[k]["status"] == "read" for k in ("registers", "receipts", "initial-claims", "claim-updates"))
    assert any("Incomplete policy continuation" in g["reason"] for g in gaps)
    result = replay_capture(run)
    assert result["next_owner"] and {x["source_id"] for x in result["missing_scope"]} == {"policy"}
    assert not (run / "batches").exists()


def test_policy_chunks_are_combined_with_original_bytes_retained(tmp_path):
    from verify_capture import require_compatible

    root = Path(__file__).resolve().parents[1]
    interview = root / capture.INTERVIEW
    original = root / "artifacts/runs/run-20261128-repair-cases/retained"
    docs = {sid: (original / name).read_bytes() for sid, _, _, name in capture.SOURCES}
    doc = json.loads(docs["policy"])
    block_id = next(k for k, v in doc["recordMap"]["block"].items()
                    if v.get("value", {}).get("value", {}).get("type") == "text")
    remaining = doc["recordMap"]["block"].pop(block_id)
    doc["cursor"] = {"stack": [{"continuation": 1}]}
    chunks = [json.dumps(doc).encode(), json.dumps({"recordMap": {"block": {block_id: remaining}},
                                                  "cursor": {"stack": []}}).encode()]
    urls = {capture.export_url(sid, url): sid for sid, url in capture.source_links(interview).items() if sid != "policy"}

    def opener(request, timeout):
        return Response(docs[urls[request.full_url]])

    manifest, gaps = capture.capture("complete", tmp_path, interview, opener,
        browser_reader=lambda url: [dict(body=chunk, url=url, observed_at=f"2026-11-27T00:00:0{i}Z")
                                    for i, chunk in enumerate(chunks)])
    run = tmp_path / "artifacts/runs/complete"
    assert all(item["status"] == "read" for item in manifest["files"])
    entries = {i["source_id"]: i for i in manifest["files"]}
    page_id = "3d80b700-541e-81ed-93eb-d386abc1dcb0"
    linked = doc["recordMap"]["block"][page_id]["value"]["value"]["content"]
    assert entries["policy"]["pieces"] == sorted(f"policy-block-{k}" for k in [page_id, *linked])
    for sid in entries["policy"]["pieces"]:
        record = (run / entries[sid]["path"]).read_bytes()
        assert record in chunks[0] or record in chunks[1]
        assert entries[sid]["url"] == entries["policy"]["url"]
    original, = [e for e in manifest["files"] if e["source_id"] == f"policy-block-{block_id}"]
    assert original["observed_at"] == "2026-11-27T00:00:01Z"
    require_compatible(run, manifest)


def test_policy_wrong_root_records_owned_gap_without_retaining_unrelated_page(tmp_path):
    root = Path(__file__).resolve().parents[1]
    interview = root / capture.INTERVIEW
    original = root / "artifacts/runs/run-20261128-repair-cases/retained"
    docs = {sid: (original / name).read_bytes() for sid, _, _, name in capture.SOURCES}
    wrong = json.loads(docs["policy"])
    block = wrong["recordMap"]["block"].pop("3d80b700-541e-81ed-93eb-d386abc1dcb0")
    wrong["recordMap"]["block"]["aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"] = block
    raw = json.dumps(wrong).encode()
    urls = {capture.export_url(sid, url): sid for sid, url in capture.source_links(interview).items()
            if sid != "policy"}

    def opener(request, timeout):
        return Response(docs[urls[request.full_url]])

    manifest, gaps = capture.capture("wrong-root", tmp_path, interview, opener,
        browser_reader=lambda url: [dict(body=raw, url=url, observed_at="2026-11-27T00:00:00Z")])
    files = {item["source_id"]: item for item in manifest["files"]}
    run = tmp_path / "artifacts/runs/wrong-root"
    assert files["policy"]["status"] == "unavailable"
    assert not list((run / "retained").glob("policy*"))
    gap = next(g for g in gaps if g["source_id"] == "policy")
    assert gap["owner"] == "Travel Administration / facilitator"
    assert "policy root" in gap["reason"]
