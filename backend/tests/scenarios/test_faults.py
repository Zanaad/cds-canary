import copy
import pickle

import pytest

from canary.detect.config import content_hash
from canary.engine import Engine
from canary.sim.hospital import DAY

ONSET = 28 * DAY + 600  # §9: live day 1, 10:00
CASES = {  # first detectors, root, deadline (min); deadlines that differ from §9 are explained in TECHNICAL_DESIGN.md §9
    "CODE_REMAP": ({"unmapped", "novel_code"}, "concept:potassium_serum", 75),
    "MISSING_FIELD": ({"null", "exec_errors"}, "concept:creatinine_serum", 75),
    "UNIT_MISMATCH": ({"unit"}, "concept:glucose_serum", 60),
    "THRESHOLD_MUTATION": (
        {"config_guardrail", "config_canary_diff"},
        "rule:HYPERK_001",
        15,
    ),
    "FEED_INTERRUPTION": ({"feed_silence"}, "feed:lab", 75),
    "LATENCY": ({"lag"}, "feed:lab", 120),
    "TERMINOLOGY_DRIFT": (
        {"mapping_regression", "config_canary_diff"},
        "valueset:amiodarone",
        DAY,
    ),
    "PARTIAL_INGESTION": ({"volume", "feed_volume"}, "feed:lab", 12 * 60),
}


def drain(eng: Engine, until: int) -> None:
    for _ in eng.run(until):
        pass


def config(eng: Engine) -> list[str]:
    return [
        content_hash(x) for x in [*eng.rules.current, *eng.registry.active.values()]
    ]


@pytest.fixture(scope="module")
def warm() -> Engine:
    eng = Engine(201)
    drain(eng, ONSET - 15)
    return eng


@pytest.mark.parametrize("ftype", CASES)
def test_fault_matrix(
    warm, ftype
):  # §14 on seed 201: first signal, root, no early resolve, restore
    eng, (first, root, deadline) = copy.deepcopy(warm), CASES[ftype]
    before = config(eng)
    fault = eng.inject(ftype)
    assert fault.start_sim_min == ONSET
    drain(eng, ONSET + deadline + 60)
    sig = next(s for s in eng.detectors.signals if s.sim_min >= ONSET)
    assert sig.detector in first and sig.sim_min <= ONSET + deadline, sig
    inc = next(
        i
        for i in eng.incidents.open()
        if i.root_node == root and i.kind == "malfunction"
    )
    tri = (
        inc.triage
    )  # §12 Phase 6: final triage names the injected type; code faults may swap
    code = {"CODE_REMAP", "TERMINOLOGY_DRIFT"}
    assert not tri["provisional"] and (
        tri["top_cause"] == ftype or {tri["top_cause"], ftype} <= code
    ), tri
    drain(eng, max(eng.now, ONSET + DAY))
    assert all(
        i.merged_into
        for i in eng.incidents.incidents.values()
        if i.status == "resolved"
    )
    eng.clear(fault.fault_id)
    drain(eng, eng.now + 4 * DAY)
    assert config(eng) == before
    assert eng.incidents.open() == []


def test_census_surge_is_not_a_malfunction(warm):
    eng = copy.deepcopy(warm)
    eng.inject("CENSUS_SURGE", {"multiplier": 1.6})
    drain(eng, ONSET + 3 * DAY)
    assert eng.gen.surge_serial > 10**6  # surge patients were admitted
    assert [
        i for i in eng.incidents.incidents.values() if i.kind == "malfunction"
    ] == []


def test_journal_replay_reproduces_signals_and_incidents():  # §14 determinism + speed independence
    def scenario(eng: Engine) -> None:
        fault = eng.inject("UNIT_MISMATCH")
        eng.inject("THRESHOLD_MUTATION", {"rule": "LACT_001", "factor": 0.1})
        drain(eng, 8 * DAY)
        eng.clear(fault.fault_id)
        drain(eng, 9 * DAY)

    a = Engine(203, warmup_days=7)
    drain(a, 7 * DAY + 600)
    c = pickle.loads(
        pickle.dumps(a)
    )  # §10: a run resumed from a snapshot equals one straight through
    scenario(a)
    scenario(c)
    assert a.incidents.incidents == c.incidents.incidents
    assert a.detectors.signals == c.detectors.signals
    b = Engine(203, warmup_days=7, journal=a.journal)
    for t in range(
        0, 9 * DAY + 37, 37
    ):  # small, odd steps: results must not depend on replay speed
        drain(b, min(t, 9 * DAY))
    assert a.incidents.incidents and a.incidents.incidents == b.incidents.incidents
    assert a.detectors.signals == b.detectors.signals
