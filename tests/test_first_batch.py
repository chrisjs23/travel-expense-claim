import hashlib
import json
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator


ROOT = Path(__file__).parents[1]
RUN = ROOT / "artifacts/runs/run-20261127-stage1"


class FirstBatchTest(unittest.TestCase):
    def test_retained_intake_snapshot(self):
        snapshot = json.loads((RUN / "batches/batch-1-intake.json").read_text())
        manifest_bytes = (RUN / "sources.json").read_bytes()
        Draft202012Validator(json.loads((ROOT / "snapshot.schema.json").read_text())).validate(snapshot)
        self.assertIsNone(snapshot["predecessor"])
        self.assertEqual(snapshot["source_binding"]["sha256"],
                         hashlib.sha256(manifest_bytes).hexdigest())
        self.assertEqual(len(snapshot["claims"]), 120)
        self.assertEqual(len({claim["claim_id"] for claim in snapshot["claims"]}), 120)
        self.assertEqual(sum(len(claim["lines"]) for claim in snapshot["claims"]), 200)
        self.assertEqual([claim["claim_id"] for claim in snapshot["claims"]
                          if claim["status"] == "withdrawn"], ["C13"])
        self.assertNotIn("C24", {claim["claim_id"] for claim in snapshot["claims"]})
        self.assertTrue(all(line["source_ids"] == ["initial-claims"]
                            for claim in snapshot["claims"] for line in claim["lines"]))


if __name__ == "__main__":
    unittest.main()
