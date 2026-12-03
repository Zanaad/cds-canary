# §10 decision table: the evaluation baseline and the fallback when no model is available. First match wins.
TABLE = (
    ("THRESHOLD_MUTATION", ("rule_config_change", "n_config_guardrail"), lambda f: f["rule_config_change"] > 0),
    ("TERMINOLOGY_DRIFT", ("valueset_config_change", "n_mapping_regression"),
     lambda f: f["valueset_config_change"] > 0 or f["n_mapping_regression"] > 0),
    ("UNIT_MISMATCH", ("n_unit", "unit_count"), lambda f: f["n_unit"] > 0),
    ("FEED_INTERRUPTION", ("n_feed_silence",), lambda f: f["n_feed_silence"] > 0),
    ("LATENCY", ("n_lag", "lag_excess"), lambda f: f["n_lag"] > 0),
    ("MISSING_FIELD", ("n_null", "null_ratio"), lambda f: f["n_null"] > 0),
    ("CODE_REMAP", ("n_novel_code", "n_unmapped"), lambda f: f["n_novel_code"] > 0 and f["n_unmapped"] > 0),
    ("PARTIAL_INGESTION", ("n_feed_volume", "feed_volume_ratio"),
     lambda f: f["n_feed_volume"] > 0 or f["feed_volume_ratio"] < 0.85),
    ("POPULATION_SHIFT", ("notice", "n_ratio", "root_volume_ratio"),
     lambda f: f["notice"] > 0 or (f["n_ratio"] == 0 and f["root_volume_ratio"] > 1.1)),
)  # fmt: skip
LABELS = tuple(label for label, _, _ in TABLE)


def triage(f: dict[str, float]) -> dict:
    label, used = next(
        ((label, used) for label, used, test in TABLE if test(f)), ("UNDETERMINED", ())
    )
    return {
        "method": "decision_table",
        "probabilities": {x: float(x == label) for x in LABELS},
        "top_cause": label,
        "top_features": list(used),
        "model_version": None,
    }
