from canary.incidents.lineage import RANK
from canary.metrics.buckets import SLOT
from canary.models import Incident, Signal

# §10 triage features: detector outputs and metrics only (never faults or ground truth)
DETECTORS = (
    "exec_errors", "unmapped", "novel_code", "null", "unit", "plausibility", "distribution", "lag",
    "feed_silence", "feed_volume", "volume", "mapping_regression", "config_guardrail", "config_canary_diff",
    "tail", "cusum", "silence", "ratio",
)  # fmt: skip
LAYERS = {
    "exec": {"exec_errors"},
    "contract": {"unmapped", "novel_code", "null", "unit", "plausibility", "distribution", "lag",
                 "feed_silence", "feed_volume", "volume", "mapping_regression"},
    "output": {"tail", "cusum", "silence", "ratio"},
    "config": {"config_guardrail", "config_canary_diff"},
}  # fmt: skip
HOURS = 2  # volume ratios look back this far
SNAPSHOT = (
    60  # §10: triage is provisional until incident open + 60 sim-min, then frozen
)
NAMES = (
    *(f"n_{d}" for d in DETECTORS),
    *(f"max_{layer}" for layer in LAYERS),
    "output_direction", "volume_down_concepts", "volume_up_concepts", "root_volume_ratio", "feed_volume_ratio",
    "unmapped_ratio", "null_ratio", "unit_count", "lag_excess", "max_psi", "canary_log2",
    "affected_rules", "at_risk_rules", "affected_concepts", "affected_feeds", "root_rank", "notice",
    "rule_config_change", "valueset_config_change",
)  # fmt: skip


def _ratio(det, concepts: list[str]) -> float:
    """Observed / expected volume of these concepts over the last HOURS."""
    b, B, k = det.b, det.base, det.b.slot - 1
    hows = [((k + 1) // 4 - 1 - j) % 168 for j in range(HOURS)]
    idx = [b.concepts[c] for c in concepts]
    obs = float(b.window(b.concept, k, 4 * HOURS)[idx, 0].sum())
    exp = float(B.volume[idx][:, hows].sum())
    return round(obs / exp, 4) if exp else 1.0


def features(
    inc: Incident, sigs: list[Signal], det, changes: list[dict]
) -> dict[str, float]:
    by = {d: [s for s in sigs if s.detector == d] for d in DETECTORS}
    f: dict[str, float] = {f"n_{d}": len(by[d]) for d in DETECTORS}
    for layer, dets in LAYERS.items():
        f[f"max_{layer}"] = max(
            (min(s.statistic / s.threshold, 100.0) for s in sigs if s.detector in dets and s.threshold > 0),
            default=0.0,
        )  # fmt: skip
    out = [s for s in sigs if s.detector in LAYERS["output"]]
    up = sum(s.direction == "up" for s in out)
    f["output_direction"] = (2 * up - len(out)) / len(out) if out else 0.0
    vol = [s for s in by["volume"] if s.scope_type == "concept"]
    f["volume_down_concepts"] = len({s.scope_id for s in vol if s.direction == "down"})
    f["volume_up_concepts"] = len({s.scope_id for s in vol if s.direction == "up"})

    kind, root = inc.root_node.split(":", 1)
    lin, rules = det.lin, {r.id: r for r in det.rules}
    if kind in ("concept", "valueset"):
        concept = root
    elif kind == "rule":
        concept = rules[root].trigger.concept
    else:
        concept = None
    f["root_volume_ratio"] = _ratio(det, [concept]) if concept else 1.0
    feeds = lin.feeds_of(inc.root_node)
    f["feed_volume_ratio"] = _ratio(
        det, [c for c, x in lin.feed_of.items() if x in feeds]
    )

    def obs_exp(d: str) -> float:
        return max(
            ((s.observed or 0) / max(s.expected or 0, 0.5) for s in by[d]), default=0.0
        )

    f["unmapped_ratio"], f["null_ratio"] = obs_exp("unmapped"), obs_exp("null")
    f["unit_count"] = max((s.observed or 0 for s in by["unit"]), default=0.0)
    f["lag_excess"] = max(
        ((s.observed or 0) - s.threshold for s in by["lag"]), default=0.0
    )
    f["max_psi"] = max((s.statistic for s in by["distribution"]), default=0.0)
    f["canary_log2"] = max(
        (
            s.statistic * (1 if s.direction == "up" else -1)
            for s in by["config_canary_diff"]
        ),
        key=abs,
        default=0.0,
    )
    f["affected_rules"], f["at_risk_rules"] = (
        len(inc.affected_rules),
        len(inc.at_risk_rules),
    )
    f["affected_concepts"], f["affected_feeds"] = (
        len(inc.affected_concepts),
        len(inc.affected_feeds),
    )
    f["root_rank"] = RANK[kind]
    f["notice"] = float(inc.kind == "population_shift_notice")

    # config changes (not restores) in the last 24 h on this incident's rules or their value sets
    ids = set(inc.affected_rules) | set(inc.at_risk_rules)
    nodes = set().union(*(lin.up[r] for r in ids)) if ids else set()
    nodes |= {f"valueset:{c}" for c in inc.affected_concepts}
    t = (det.b.slot) * SLOT
    recent = [
        c
        for c in changes
        if c["kind"] == "change" and t - c["sim_min"] <= 24 * 60 and c["node"] in nodes
    ]
    f["rule_config_change"] = float(any(c["node"].startswith("rule:") for c in recent))
    f["valueset_config_change"] = float(
        any(c["node"].startswith("valueset:") for c in recent)
    )
    return {n: float(f[n]) for n in NAMES}
