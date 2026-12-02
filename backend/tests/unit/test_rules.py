from canary.models import NormalizedEvent, RawEvent
from canary.pipeline.normalizer import normalize
from canary.rules.engine import RuleEngine
from canary.rules.schema import load_rules
from canary.terminology.registry import Registry

REG = Registry.load()
RULES = {r.id: r for r in load_rules(REG)}
DAY = 1440


def ev(kind, concept=None, value=None, t=0, **attrs):
    return NormalizedEvent.model_construct(
        seq=t, event_id=str(t), feed="lab", kind=kind, patient_id="P1", encounter_id="E1", code_system="LOINC",
        code="x", value=value, unit=None, event_time=t, ingest_time=t, attrs=attrs, fault_tags=[],
        concept_id=concept, unit_ok=None, plausible=None,
    )  # fmt: skip


def outcomes(rule_id, *events):
    eng = RuleEngine([RULES[rule_id]])
    return [o.outcome for e in events for o in eng.process(e)]


def k(value, t, **attrs):
    return ev("lab_result", "potassium_serum", value, t, **attrs)


def test_value_compare_null_suppression_and_historical():
    assert outcomes("HYPERK_001", k(6.0, 0), k(6.1, 10), k(6.5, 729), k(None, 800), k(6.2, 730)) == [
        "not_met", "fired", "suppressed", "skipped_missing_input", "fired",
    ]  # fmt: skip
    assert outcomes("HYPERK_001", k(7.0, 0, historical=True)) == []


def test_delta_from_min_window_edges():
    cr = [
        ev("lab_result", "creatinine_serum", v, t)
        for v, t in [(1.0, 0), (1.29, DAY), (1.30, 2 * DAY), (1.7, 4 * DAY + 1)]
    ]
    assert outcomes("AKI_CR_001", *cr) == ["not_met", "not_met", "fired", "not_met"]


def test_ratio_to_first_needs_heparin_and_errors_are_caught():
    plt = lambda v, t: ev("lab_result", "platelets_blood", v, t)
    heparin = ev("med_order", "heparin", t=10)
    assert outcomes(
        "HEPPLT_001", plt(200, 0), heparin, plt(101, DAY), plt(100, 2 * DAY)
    ) == ["not_met", "not_met", "fired"]
    assert outcomes("HEPPLT_001", plt(0.0, 0), heparin, plt(50, DAY)) == [
        "not_met",
        "error",
    ]  # 50 / 0


def test_med_duration_and_no_result_within():
    amio = lambda days: ev("med_active", "amiodarone", t=0, start_sim_min=-days * DAY)
    chart = ev("chart_open", t=30)  # valueless trigger: never null-checked
    old_tsh = ev("lab_result", "tsh", 2.0, -100 * DAY, historical=True)
    assert outcomes("AMIOTSH_001", amio(400), chart) == ["fired"]
    assert outcomes("AMIOTSH_001", amio(400), old_tsh, chart) == ["not_met"]
    assert outcomes("AMIOTSH_001", amio(100), chart) == ["not_met"]


def test_registry_versions_and_normalizer():
    reg = Registry.load()
    v2 = reg.update("amiodarone", codes=["RXNORM:7030"])
    assert v2.version == 2 and reg.versions["amiodarone"][0].codes == ["RXNORM:703"]
    assert (
        reg.lookup("RXNORM", "703") is None
        and reg.lookup("RXNORM", "7030") == "amiodarone"
    )
    raw = RawEvent(
        seq=0, event_id="0", feed="lab", kind="lab_result", patient_id="P1", encounter_id="E1", code_system="LOINC",
        code="2345-7", value=3.5, unit="mmol/L", event_time=0, ingest_time=0,
    )  # fmt: skip
    n = normalize(raw, reg)
    assert (n.concept_id, n.unit_ok, n.plausible) == ("glucose_serum", False, False)
