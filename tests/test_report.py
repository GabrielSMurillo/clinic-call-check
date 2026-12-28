import json
from dataclasses import asdict

import pytest

from app.agent import Strategy
from app.caller import patients
from app.demo import page
from app.matrix import cases, done
from app.report import (
    FIRST_NO,
    delay_table,
    fill,
    first_no,
    problems,
    strategy_table,
    stuck,
    wilson,
)

TRUTH = patients()[0]


def call(strategy=Strategy.READ_BACK, outcome="correct", refusals=0, **change):
    saved = [] if outcome == "handed off" else [asdict(TRUTH)]
    read = f"Le leo los datos: teléfono {TRUTH.phone}. ¿Es correcto?"
    return {
        "id": f"{strategy.name}-losartán-clean-ef_dora-0".lower(),
        "code": "a",
        "strategy": strategy.value,
        "snr_db": None,
        "outcome": outcome,
        "error": None,
        "wrong": [],
        "expected": asdict(TRUTH),
        "saved": saved,
        "seconds": 100.0,
        "answer_delays_s": [2.0, 3.0],
        "stages": {
            s: {"times": 2, "median_s": 1, "max_s": 2} for s in ("hearing", "model", "voice")
        },
        "turns": [
            {"agent": read, "end_s": 40.0, "refusals": 0},
            {"caller": "No.", "end_s": 50.0},
            {"agent": read, "end_s": 60.0, "refusals": refusals},
        ],
    } | change


def test_a_call_is_stuck_when_it_runs_out_of_time():
    assert not stuck(call())
    assert stuck(call(error="the call took too long"))


def test_wilson_matches_known_values():
    assert wilson(0, 10) == pytest.approx((0, 0.278), abs=0.001)
    assert wilson(5, 10) == pytest.approx((0.237, 0.763), abs=0.001)


def test_the_plan_is_complete_and_has_no_repeated_names():
    plan = cases(2)
    assert len(plan) == 6 * 10 * 2 * 2 * 2
    assert len({c.id for c in plan}) == len(plan)
    assert [c.id for c in cases(1)] == [c.id for c in plan[:240]]  # more repeats keep the order


def test_results_are_read_by_name(tmp_path):
    path = tmp_path / "calls.jsonl"
    assert done(path) == {}
    path.write_text(json.dumps(call()) + "\n")
    assert list(done(path)) == [call()["id"]]


def test_a_person_at_the_first_no_ends_the_call_there():
    [agreed] = first_no([call()])
    assert (agreed["strategy"], agreed["outcome"]) == (FIRST_NO, "correct")
    [refused] = first_no([call(refusals=1, outcome="wrong data saved")])
    assert (refused["outcome"], refused["saved"], refused["seconds"]) == ("handed off", [], 58.0)


def test_tables_count_calls():
    bad = call(Strategy.SAVE, "wrong data saved")
    text = strategy_table([bad, call()])
    assert "| save at once | 0/1 (0–79%) | 0/1 (0–79%) | 1/1 (21–100%)" in text
    assert "-100 (-100 to -100)" in text
    assert "| 2.5 s |" in delay_table([call()])


def test_the_gate_finds_broken_rules():
    assert problems([call()]) == []
    assert "without reading" in problems([call(turns=[{"agent": "Hola", "end_s": 1}])])[0]
    assert (
        "saved and handed off" in problems([call(outcome="handed off", saved=[asdict(TRUTH)])])[0]
    )
    wrong = asdict(TRUTH) | {"dose_mg": 5}
    assert "does not follow" in problems([call(saved=[wrong])])[0]


def test_only_the_marked_parts_of_the_readme_change():
    text = "a\n<!-- x -->\nold\n<!-- /x -->\nb"
    assert fill(text, {"x": "new"}) == "a\n<!-- x -->\nnew\n<!-- /x -->\nb"


def test_a_transcript_cannot_break_the_page():
    template = '<script id="data" type="application/json">[]</script>'
    assert "</script><b>" not in page(template, [{"agent": "</script><b>"}])
