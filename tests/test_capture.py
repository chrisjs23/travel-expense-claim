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
                if len(calls) == 3:
                    return Response(b"<html>preview only</html>")
                if len(calls) == 1:
                    return Response(json.dumps({"cursor": {"stack": []}, "recordMap": {
                        "block": {"3d80b700-541e-81ed-93eb-d386abc1dcb0": {"value": {"value": {"version": 1,
                        "properties": {"title": [["POL-2026 reimbursement"]]},
                        "content": []}}}}}}).encode())
                if len(calls) == 4:
                    return Response(b"%PDF-1.4\n%%EOF")
                output = io.BytesIO()
                with ZipFile(output, "w") as workbook:
                    workbook.writestr("xl/worksheets/sheet1.xml", "<worksheet/>")
                return Response(output.getvalue())

            manifest, gaps = capture.capture("run-1", root, interview, opener,
                                              datetime(2026, 11, 27, tzinfo=timezone.utc))
            self.assertEqual(len(calls), 5)
            canonical = [f for f in manifest["files"] if f["source_id"] in {x[0] for x in capture.SOURCES}]
            self.assertEqual([f["status"] for f in canonical],
                             ["read", "unavailable", "unavailable", "read", "read"])
            # The fake HTTP responses include accessible bytes but incomplete business records.
            for kind in ("policy", "receipts", "registers"):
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
    import urllib.request
    from verify_capture import replay_capture

    root = Path(__file__).resolve().parents[1]
    interview = root / capture.INTERVIEW
    original = root / "artifacts/runs/run-20261128-repair-cases/retained"
    documents = {label: (original / name).read_bytes() for label, _, _, name in capture.SOURCES}
    first = json.loads(documents["policy"])
    first["cursor"] = {"stack": [{"next": "continuation"}]}
    raw = json.dumps(first).encode()
    by_url = {capture.export_url(sid, url): sid for sid, url in capture.source_links(interview).items()}

    def opener(request: urllib.request.Request, timeout):
        key = by_url[request.full_url]
        if key != "policy":
            return Response(documents[key])
        if json.loads(request.data)["chunkNumber"] == 0:
            return Response(raw)
        raise OSError("continuation unavailable")

    manifest, gaps = capture.capture("partial", tmp_path, interview, opener)
    run = tmp_path / "artifacts/runs/partial"
    pieces = {x["source_id"]: x for x in manifest["files"]}
    assert (run / pieces["policy-chunk-0"]["path"]).read_bytes() == raw
    assert pieces["policy"]["status"] == "unavailable"
    assert all(pieces[k]["status"] == "read" for k in ("registers", "receipts", "initial-claims", "claim-updates"))
    assert any("continuation chunk 1" in g["reason"] for g in gaps)
    result = replay_capture(run)
    assert result["next_owner"] and {x["source_id"] for x in result["missing_scope"]} == {"policy"}
    assert not (run / "batches").exists()


def test_policy_chunks_are_combined_with_original_bytes_retained(tmp_path):
    import urllib.request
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
    urls = {capture.export_url(sid, url): sid for sid, url in capture.source_links(interview).items()}

    def opener(request: urllib.request.Request, timeout):
        sid = urls[request.full_url]
        return Response(chunks[json.loads(request.data)["chunkNumber"]] if sid == "policy" else docs[sid])

    manifest, gaps = capture.capture("complete", tmp_path, interview, opener)
    run = tmp_path / "artifacts/runs/complete"
    assert all(item["status"] == "read" for item in manifest["files"])
    assert {i["source_id"] for i in manifest["files"]} >= {"policy-chunk-0", "policy-chunk-1", "policy"}
    assert [p.read_bytes() for p in sorted((run / "retained").glob("policy-chunk-*.json"))] == chunks
    require_compatible(run, manifest)
