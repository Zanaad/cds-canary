from canary.metrics.buckets import RING


def render(engine) -> str:
    """Prometheus text exposition (§11 /metrics)."""
    lines: list[str] = []

    def metric(
        name: str, kind: str, help_: str, samples: list[tuple[str, float]]
    ) -> None:
        lines.extend([f"# HELP {name} {help_}", f"# TYPE {name} {kind}"])
        lines.extend(f"{name}{labels} {value:g}" for labels, value in samples)

    metric(
        "canary_events_processed_total",
        "counter",
        "Events processed.",
        [("", engine.events if engine else 0)],
    )
    if engine is None:
        return "\n".join(lines) + "\n"
    b, base = engine.buckets, engine.detectors.base
    last = b.slot - 1
    how = (b.slot // 4 - 1) % 168
    rw, cw = b.window(b.rule, last), b.window(b.concept, last)
    metric("canary_rule_firings_last_hour", "gauge", "Rule firings in the last 60 min.",
           [(f'{{rule="{r}"}}', rw[i, 1]) for r, i in b.rules.items()])  # fmt: skip
    if base is not None:
        metric("canary_rule_expected_per_hour", "gauge", "Expected firings this hour (λ0).",
               [(f'{{rule="{r}"}}', base.fired[i, how]) for r, i in b.rules.items()])  # fmt: skip
    metric("canary_concept_volume_last_hour", "gauge", "Concept events in the last 60 min.",
           [(f'{{concept="{c}"}}', cw[i, 0]) for c, i in b.concepts.items()])  # fmt: skip
    metric("canary_feed_lag_p95_minutes", "gauge", "Ingest lag p95 in the last 15 min.",
           [(f'{{feed="{f}"}}', b.lag_p95[i, last % RING]) for f, i in b.feeds.items()])  # fmt: skip
    open_ = engine.incidents.open()
    metric("canary_open_incidents", "gauge", "Open incidents by severity.",
           [(f'{{severity="{v}"}}', sum(x.severity == v for x in open_)) for v in ("SEV1", "SEV2", "SEV3", "NOTICE")])  # fmt: skip
    return "\n".join(lines) + "\n"
