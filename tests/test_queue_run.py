import hashlib
import json
from pathlib import Path


RUN = Path(__file__).resolve().parents[1] / "artifacts/runs/run-20261127-stage2-verified"


def test_retained_queue_and_history_are_batch_bound():
    queue = json.loads((RUN / "repair-queue-batch-1.json").read_text())
    history = json.loads((RUN / "repair-queue-history.json").read_text())
    assert len(queue) == 22
    assert len({item["item_id"] for item in queue}) == len(queue)
    assert all(item["run_id"] == RUN.name and item["batch_id"] == "batch-1"
               and item["status"] == "open" for item in queue)
    assert history[0]["snapshot_sha256"] == hashlib.sha256(
        (RUN / "batches/batch-1.json").read_bytes()).hexdigest()
    assert history[0]["item_ids"] == [item["item_id"] for item in queue]
    by_id = {item["item_id"]: item for item in queue}
    assert by_id["claim:C08:r1:line:COST-08"]["owner"] == "EMP-01"
    assert by_id["claim:C08:r1:line:COST-08"]["missing_fact"] == (
        "Settled merchant payment proof missing")
    assert by_id["claim:C09:r1:reason"]["owner"] == "EMP-01"
    assert by_id["claim:C21:r1:reason"]["owner"] == "LEAD-01"
    assert by_id["claim:C110:r1:line:COST-110-1"]["owner"] == "FIN-01"
    assert by_id["cancellation:TC121:cancellation-TC121-costs"]["owner"] == "FIN-01"
