from canary.ai import classifier, narrator, rules_baseline
from canary.ai.features import NAMES
from canary.models import Incident, Signal


def test_narrator_grounding_and_denylist():  # §10 rejection rules
    inc = Incident(incident_id="I00001", kind="malfunction", severity="SEV1", title="Unit on glucose_serum",
                   root_node="concept:glucose_serum", affected_rules=["HYPOGLY_001"], opened_sim_min=0,
                   updated_sim_min=0)  # fmt: skip
    sig = Signal(signal_id="S000001", detector="unit", scope_type="concept", scope_id="glucose_serum", sim_min=0,
                 statistic=12.0, threshold=5.0, direction="up", observed=12.0, expected=0.0, details={},
                 severity_hint="SEV1")  # fmt: skip
    f = dict.fromkeys(NAMES, 0.0) | {"n_unit": 1.0}
    tri = rules_baseline.triage(f) | {"provisional": False}
    assert tri["top_cause"] == "UNIT_MISMATCH"
    data = narrator.inputs(inc, [sig], tri)
    good = narrator.narrate(data)
    assert (
        narrator.check(good, data) == []
        and "observed 12 vs expected 0" in good["summary"]
    )
    for bad, problem in (
        ({"summary": good["summary"] + " Give 50 units."}, "denylisted wording"),
        (
            {"summary": good["summary"] + " About 37 results were lost."},
            "ungrounded number 37",
        ),
        ({"probable_cause": "LATENCY"}, "cause not allowed"),
        ({"evidence_ids": ["S999999"]}, "unknown evidence id"),
        (
            {"recommended_checks": [{"id": "restart_server", "text": ""}]},
            "check not allowed",
        ),
    ):
        assert problem in narrator.check(good | bad, data)


def test_triage_falls_back_to_decision_table(
    tmp_path, monkeypatch
):  # §12: the app works with the model deleted
    assert classifier.load(tmp_path / "model.joblib") is None
    monkeypatch.setattr(classifier, "MODEL", tmp_path / "model.joblib")
    f = dict.fromkeys(NAMES, 0.0) | {"n_feed_silence": 1.0}
    assert classifier.triage(f)["method"] == "decision_table"
    assert classifier.triage(f)["top_cause"] == "FEED_INTERRUPTION"
