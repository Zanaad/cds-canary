from canary.models import Signal

# §7: exec, contract (minus volume, feed_volume, distribution), mapping and config signals mean malfunction
EVIDENCE = {
    "exec_errors", "unmapped", "novel_code", "null", "unit", "plausibility", "lag", "feed_silence",
    "mapping_regression", "config_guardrail", "config_canary_diff",
}  # fmt: skip
OUTPUT = {"tail", "cusum", "silence", "ratio"}
LOOKBACK = 120


def population_shift(det, lin, s: Signal) -> bool:
    """§7: a rule output signal is a population-shift notice when its lineage is clean, the ratio is quiet
    and the rule's volume source moved the same way by ≥ 10% over 6 h."""
    if s.scope_type != "rule" or s.detector not in OUTPUT:
        return False
    nodes = lin.up[s.scope_id]
    for x in reversed(det.signals):
        if (
            s.sim_min - x.sim_min > LOOKBACK + 15
        ):  # signals are appended in (near) time order
            break
        if (
            x.detector in EVIDENCE
            and f"{x.scope_type}:{x.scope_id}" in nodes
            and s.sim_min - x.sim_min <= LOOKBACK
        ):
            return False
    node = f"rule:{s.scope_id}"
    if ("ratio_up", node) in det.active or ("ratio_down", node) in det.active:
        return False
    ratio = det.volume_ratio(s.scope_id)
    return ratio >= 1.10 if s.direction == "up" else ratio <= 0.90
