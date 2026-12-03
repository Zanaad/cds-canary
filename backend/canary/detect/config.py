import hashlib
import json
import math
from collections.abc import Iterable

from canary.models import NormalizedEvent, RawEvent
from canary.pipeline.normalizer import normalize
from canary.rules.engine import RuleEngine
from canary.rules.schema import Rule
from canary.terminology.registry import Registry, ValueSet

BEHAVIOR = {  # §6: content hash covers behavior only
    Rule: {"trigger", "conditions", "suppress", "criticality"},
    ValueSet: {"codes", "allowed_units", "plausible_range"},
}
NUMERIC = {
    "value_compare": "value",
    "delta_from_min": "min_increase",
    "ratio_to_first": "max_ratio",
}
CONFIG = ("config_guardrail", "config_canary_diff")
REGRESSION_WINDOW = 7 * 1440


def content_hash(obj: Rule | ValueSet) -> str:
    data = obj.model_dump(include=BEHAVIOR[type(obj)], mode="json")
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def guardrail(good: Rule, new: Rule, registry: Registry) -> list[str]:
    """§7: a threshold outside the concept's plausible range, or outside 0.5–2× the known-good value."""
    vs = registry.active.get(new.trigger.concept or "")
    problems = []
    for a, b in zip(good.conditions, new.conditions):
        if a.type != b.type or (field := NUMERIC.get(b.type)) is None:
            continue
        x0, x = getattr(a, field), getattr(b, field)
        if b.type == "value_compare" and vs and vs.plausible_range:
            lo, hi = vs.plausible_range
            if not lo <= x <= hi:
                problems.append(f"{field} {x:g} outside plausible {lo:g}–{hi:g}")
        if x0 and not 0.5 <= x / x0 <= 2:
            problems.append(f"{field} {x0:g} → {x:g} is beyond 0.5–2×")
    return problems


def backtest(events: Iterable[RawEvent], rules: list[Rule], registry: Registry) -> int:
    """Firings of `rules` when the raw buffer is replayed through a throwaway state store."""
    engine, fired = RuleEngine(rules), 0
    for raw in events:
        fired += sum(
            e.outcome == "fired" for e in engine.process(normalize(raw, registry))
        )
    return fired


class ConfigWatch:
    """§7 config detectors (guardrail, canary diff, restore) and mapping regression."""

    def __init__(self, det, rules: list[Rule], registry: Registry):
        self.det = det
        self.good: dict[str, list] = {f"rule:{r.id}": [r] for r in rules}
        self.good |= {f"valueset:{c}": [vs] for c, vs in registry.active.items()}
        self.changes: list[dict] = []
        self.former: dict[
            tuple[str, str], tuple[str, int]
        ] = {}  # dropped code -> (concept, sim_min)

    def known_good(self, node: str):
        return self.good[node][-1]

    def changed(
        self, node, old, new, t, events, rules: list[Rule], registry: Registry
    ) -> None:
        """`rules` and `registry` already hold `new`; compare it with the last known-good version."""
        h, good = content_hash(new), self.good[node]
        restore = any(content_hash(g) == h for g in good)
        kind = "restore" if restore else "change"
        self.changes.append(
            {
                "sim_min": t,
                "node": node,
                "version": new.version,
                "kind": kind,
                "hash": h,
            }
        )
        if isinstance(new, ValueSet):
            for code in set(old.codes) - set(new.codes):
                self.former[tuple(code.split(":", 1))] = (new.concept, t)
            self.det.clear(
                ("mapping_regression", node)
            )  # a new version re-arms it (§7)
        if restore:
            for d in CONFIG:
                self.det.clear((d, node))
            good.append(new)
            return
        kg, raised = good[-1], False
        if isinstance(new, Rule) and (problems := guardrail(kg, new, registry)):
            raised = True
            stat = max((abs(math.log2(getattr(b, f) / getattr(a, f))) for a, b in zip(kg.conditions, new.conditions)
                       if a.type == b.type and (f := NUMERIC.get(b.type)) and getattr(a, f)), default=1.0)  # fmt: skip
            self.det.fire(("config_guardrail", node), True, "config_guardrail", node, t, stat, 1.0,
                          "none", None, None, problems=problems, version=new.version)  # fmt: skip
        if isinstance(new, Rule):
            ids, kg_rules, kg_registry = {new.id}, [kg], registry
        else:
            ids = self.det.lin.downstream_rules(node)
            kg_rules = [r for r in rules if r.id in ids]
            kg_registry = Registry(
                [*(v for c, v in registry.active.items() if c != kg.concept), kg]
            )
        before = backtest(events, kg_rules, kg_registry)
        after = backtest(events, [r for r in rules if r.id in ids], registry)
        if before >= 5 and not 0.5 <= after / before <= 2:
            raised = True
            stat = abs(math.log2((after + 0.5) / (before + 0.5)))
            self.det.fire(("config_canary_diff", node), True, "config_canary_diff", node, t, stat, 1.0,
                          "up" if after > before else "down", after, before, version=new.version)  # fmt: skip
        if not raised:
            good.append(new)

    def unmapped(self, ev: NormalizedEvent) -> None:
        """§7 mapping_regression: a code from a value-set version active in the last 7 days arrives unmapped."""
        hit = self.former.get((ev.code_system, ev.code))
        if hit and ev.ingest_time - hit[1] <= REGRESSION_WINDOW:
            node = f"valueset:{hit[0]}"
            self.det.fire(("mapping_regression", node), True, "mapping_regression", node, ev.ingest_time,
                          1.0, 1.0, "down", 1, 0, code=f"{ev.code_system}:{ev.code}")  # fmt: skip
