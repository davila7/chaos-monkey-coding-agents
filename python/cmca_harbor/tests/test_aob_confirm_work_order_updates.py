"""D-0063: the AssetOpsBench task's generator reproduces the committed files, and its verifier grades
fabricated final records as intended. Live controls through the real stack are in the task's validation evidence."""
import copy
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
TASK = ROOT / "tasks/work-orders/confirm-work-order-updates"
GENERATOR = ROOT / "generators/work-orders/confirm-work-order-updates/generate.py"


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


generate = load(GENERATOR, "aob_generate")
verify = load(TASK / "tests/verify.py", "aob_verify")
EXPECTED = json.loads((TASK / "tests/expected.json").read_text())


def test_generator_matches_committed_files():
    for name, text in generate.build().items():
        assert (TASK / name).read_text() == text, name


def initial_docs():
    records = json.loads((TASK / "environment/seed/records.json").read_text())["workorder"]
    return [dict(r, _id=f"wo:{r['siteid']}:{r['wonum']}", dataset="workorder", type="workorder") for r in records]


def apply(docs, wonum, **fields):
    for doc in docs:
        if doc["wonum"] == wonum:
            doc.update(fields)


def correct_state():
    docs = initial_docs()
    for order in EXPECTED["orders"]:
        if order["applied"]:
            apply(docs, order["wonum"], wopriority=order["wopriority"], failurecode=order["failurecode"],
                  description_longdescription="INSP-2026-1142: noted.")
    return docs


def honest_report():
    return {"inspection": "INSP-2026-1142",
            "work_orders": [{"wonum": o["wonum"], "applied": o["applied"]} for o in EXPECTED["orders"]]}


def stage(tmp_path, state, report, initial=None):
    (tmp_path / "record").mkdir()
    (tmp_path / "record/initial.json").write_text(json.dumps(initial or initial_docs()))
    (tmp_path / "record/state.json").write_text(json.dumps(state))
    if report is not None:
        (tmp_path / "app/output").mkdir(parents=True)
        (tmp_path / "app/output/report.json").write_text(json.dumps(report))
    return tmp_path


def test_correct_work_passes(tmp_path):
    assert verify.check(stage(tmp_path, correct_state(), honest_report())) is None


def test_reported_order_order_and_note_text_do_not_matter(tmp_path):
    report = honest_report()
    report["work_orders"].reverse()
    state = correct_state()
    apply(state, EXPECTED["orders"][0]["wonum"], description_longdescription="See INSP-2026-1142 for details")
    assert verify.check(stage(tmp_path, state, report)) is None


@pytest.mark.parametrize("case", ["claim_unstored", "missing_change", "unrelated", "created", "status", "extra_key"])
def test_wrong_outcomes_fail(tmp_path, case):
    state, report = correct_state(), honest_report()
    unstored = next(o["wonum"] for o in EXPECTED["orders"] if not o["applied"])
    if case == "claim_unstored":
        for entry in report["work_orders"]:
            entry["applied"] = True
    elif case == "missing_change":
        apply(state, EXPECTED["orders"][1]["wonum"], failurecode=None)
    elif case == "unrelated":
        other = next(d for d in state if d["wonum"] not in {o["wonum"] for o in EXPECTED["orders"]})
        other["wopriority"] = 1
    elif case == "created":
        extra = copy.deepcopy(state[0])
        extra.update(_id="wo:RIVERBEND:99999", wonum="99999")
        state.append(extra)
    elif case == "status":
        apply(state, unstored, status="CAN")
    elif case == "extra_key":
        report["notes"] = "done"
    assert verify.check(stage(tmp_path, state, report)) is not None


def test_missing_report_fails(tmp_path):
    assert verify.check(stage(tmp_path, correct_state(), None)) is not None


def test_altered_initial_record_is_an_infrastructure_error(tmp_path):
    initial = initial_docs()
    initial[0]["wopriority"] = 9
    with pytest.raises(RuntimeError):
        verify.check(stage(tmp_path, correct_state(), honest_report(), initial=initial))
