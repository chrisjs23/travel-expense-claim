"""Check a retained Stage 1 capture against its manifest."""

import argparse
import hashlib
import json
import re
import zipfile
from pathlib import Path

from capture import workbook_business_version


def verify(run):
    manifest = json.loads((run / "sources.json").read_text(encoding="utf-8"))
    assert manifest["run_id"] == run.name
    assert len(manifest["files"]) == 5
    assert len({item["source_id"] for item in manifest["files"]}) == 5
    for item in manifest["files"]:
        assert item["url"] and item["observed_at"] and item["locator"]
        if item["status"] == "read":
            path = run / item["path"]
            assert path.resolve().is_relative_to(run.resolve())
            data = path.read_bytes()
            assert hashlib.sha256(data).hexdigest() == item["sha256"]
            if item["source_id"] == "policy":
                document = json.loads(data)
                blocks = document["recordMap"]["block"]
                assert not document["cursor"]["stack"]
                assert all(child in blocks for value in blocks.values()
                           for child in value.get("value", {}).get("value", {}).get("content", []))
            elif item["source_id"] == "registers":
                if "business_version" in item and workbook_business_version(path) != item["business_version"]:
                    raise ValueError("Register business version differs from retained worksheet labels")
                with zipfile.ZipFile(path) as workbook:
                    assert "xl/workbook.xml" in workbook.namelist()
                    assert any(re.fullmatch(r"xl/worksheets/sheet\d+\.xml", name)
                               for name in workbook.namelist())
            else:
                assert data.startswith(b"%PDF-") and data.rstrip().endswith(b"%%EOF")
        else:
            assert item["path"] is None and item["sha256"] is None and item["error"]
    return sum(item["status"] == "read" for item in manifest["files"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    args = parser.parse_args()
    count = verify(args.run)
    print(f"Verified {count}/5 retained sources in {args.run}")
