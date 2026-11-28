import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from full_delivery import deliver
from fx_delivery import merge_rate, parse_delivery, read_bound_rate
from verify_ancestry import verify_ancestry
from verify_run import replay_run
from workbook import load_registers


ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "artifacts/runs/run-20261128-repair-cases"
FIXTURE = ROOT / "tests/fixtures/c116-demo-fx.json"


def test_operator_can_import_and_reopen_a_partially_repaired_claim(tmp_path):
    runs = tmp_path / "artifacts/runs"
    runs.mkdir(parents=True)
    shutil.copy2(ROOT / "snapshot.schema.json", tmp_path)
    for name in verify_ancestry(BASE):
        shutil.copytree(BASE.parent / name, runs / name)
    tool = ROOT / "skills/travel-expense-claim/offline_replay.py"
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(str(Path(p).resolve()) for p in sys.path if p))
    subprocess.run([sys.executable, str(tool), BASE.name, "demo", "--fx-delivery", str(FIXTURE),
                    "--reason", "Isolated operator handoff check"], cwd=tmp_path, env=env, check=True)
    run = runs / "demo"
    state = json.loads((run / "batches/batch-5.json").read_bytes())
    prior = json.loads((run / "batches/batch-4.json").read_bytes())
    claims = {c["claim_id"]: c for c in state["claims"]}
    changed = {c["claim_id"] for c in prior["claims"] if c != claims[c["claim_id"]]}
    assert changed == {"C22", "C116"}
    assert all(state[key] == prior[key] for key in ("requests", "admitted_event_ids", "payment_proposals", "travel_cancellations"))
    c116 = claims["C116"]
    assert [(l["cost_id"], l["allowed_cents"]) for l in c116["lines"]] == [("COST-116-1", None), ("COST-116-2", 1170)]
    assert (c116["status"], c116["authorized_cents"], c116["balance_cents"], c116["paid_cents"]) == ("held", None, None, 0)
    assert claims["C22"]["allowed_cents"] == 5265 and claims["C22"]["authorized_cents"] is None
    case = next(c for c in json.loads((run / "repair-queue-batch-5.json").read_bytes()) if c["subject_id"] == "C116")
    assert case["open_step_count"] == 1 and case["next_owner"] == "FIN-01" and case["next_step_id"].endswith("COST-116-1:cap")
    proof, = [s for s in case["steps"] if s["status"] == "completed"]
    assert proof["evidence"][0]["source_id"] == "fx-delivery"
    assert proof["evidence"][0]["delivery_sha256"] == state["fx_delivery"]["sha256"]
    assert (run / state["fx_delivery"]["path"]).read_bytes() == FIXTURE.read_bytes()
    report = (run / "report.md").read_text()
    assert "# Isolated FX demonstration" in report and "COST-116-2 (transport) | GBP 10.00 | 1.17 | 11.70" in report
    assert all(path.read_bytes() == data for path, data in deliver(run, write=False).items())
    reopened = subprocess.run([sys.executable, str(tool.with_name("trace.py")), str(run), "C116", "--current"],
                              cwd=tmp_path, env=env, text=True, capture_output=True, check=True)
    view = json.loads(reopened.stdout)
    assert view["claim"]["lines"] == c116["lines"] and view["claim"]["status"] == "held"
    assert "next_owner" not in view["claim"] and view["uses_test_evidence"] is True
    assert view["next_owner"] == "FIN-01" and view["batch_id"] == "batch-5"
    assert replay_run(tmp_path, run.name)
    # A retry in a linked run keeps the same batch and all business results.
    subprocess.run([sys.executable, str(tool), "demo", "retry", "--fx-delivery", str(FIXTURE),
                    "--reason", "Retry the same receipt"], cwd=tmp_path, env=env, check=True)
    retry = json.loads((runs / "retry/batches/batch-5.json").read_bytes())
    assert not (runs / "retry/batches/batch-6.json").exists()
    assert all(retry[k] == state[k] for k in ("claims", "requests", "admitted_event_ids", "payment_proposals"))
    # A changed retained delivery breaks its binding, even when the new value is syntactically valid.
    p = run / state["fx_delivery"]["path"]
    p.write_text(p.read_text().replace("1.17", "1.18"))
    with pytest.raises(ValueError, match="binding"):
        read_bound_rate(run, state, json.loads((run / "sources.json").read_bytes()))


def test_rate_cannot_overwrite_an_existing_id_or_currency_date():
    manifest = json.loads((BASE / "sources.json").read_bytes())
    _, rate = parse_delivery(FIXTURE.read_bytes(), 5, manifest)
    sheets = load_registers(BASE / "retained/registers.xlsx")
    merge_rate(sheets, rate)
    merge_rate(sheets, rate)
    assert sheets["FX"].count(rate) == 1
    for changes in ({"Rate reference": "second-rate"}, {"Currency": "USD"}, {"EUR per currency unit": "1.18"}):
        with pytest.raises(ValueError, match="Conflicting"):
            merge_rate(sheets, dict(rate, **changes))


@pytest.mark.parametrize("field,value", [("Rate date", "2026-11-16"), ("EUR per currency unit", "-1"),
                                         ("EUR per currency unit", "NaN")])
def test_fx_deliveries_respect_the_case_clock_and_positive_rates(field, value):
    doc = json.loads(FIXTURE.read_bytes())
    doc["rate"][field] = value
    with pytest.raises(ValueError):
        parse_delivery(json.dumps(doc), 5, json.loads((BASE / "sources.json").read_bytes()))
