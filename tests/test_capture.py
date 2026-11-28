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
            self.assertEqual([f["status"] for f in manifest["files"]],
                             ["read", "unavailable", "unavailable", "read", "read"])
            self.assertEqual(len(gaps), 4)
            self.assertIn("workbook business revision", {gap["scope"] for gap in gaps})
            self.assertIsNone(manifest["files"][1]["path"])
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
