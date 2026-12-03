from collections import defaultdict

from canary.rules.schema import Rule
from canary.terminology.registry import Registry

FEED_OF_SYSTEM = {"LOINC": "lab", "RXNORM": "pharmacy"}
FEED_OF_KIND = {"lab_result": "lab", "med_active": "pharmacy", "med_order": "pharmacy"}
TIER = {"high": "H", "medium": "M", "low": "L"}
RANK = {
    "feed": 0,
    "valueset": 1,
    "concept": 2,
    "rule": 3,
}  # most upstream first (§8 root)


class Lineage:  # feed → code → valueset → concept → rule (§8)
    def __init__(self, rules: list[Rule], registry: Registry):
        self.crit = {r.id: r.criticality for r in rules}
        self.feed_of = {
            c: FEED_OF_SYSTEM[vs.codes[0].split(":", 1)[0]]
            for c, vs in registry.active.items()
        }
        self.down: dict[str, set[str]] = defaultdict(set)
        self.up: dict[str, set[str]] = {}  # rule -> its lineage nodes, itself included
        for r in rules:
            nodes = {f"rule:{r.id}"}
            concepts = {r.trigger.concept} | {
                getattr(c, "concept", None) for c in r.conditions
            }
            for c in concepts - {None}:
                nodes |= {f"concept:{c}", f"valueset:{c}"}
                nodes |= {
                    f"feed:{FEED_OF_SYSTEM[code.split(':', 1)[0]]}"
                    for code in registry.active[c].codes
                }
            if r.trigger.concept is None:
                nodes.add(f"feed:{FEED_OF_KIND.get(r.trigger.event_kind, 'adt')}")
            self.up[r.id] = nodes
            for n in nodes:
                self.down[n].add(r.id)

    def downstream_rules(self, node: str) -> set[str]:
        return self.down.get(node, set())

    def feeds_of(self, node: str) -> set[str]:
        kind, x = node.split(":", 1)
        if kind == "feed":
            return {x}
        if kind == "rule":
            return {n[5:] for n in self.up[x] if n.startswith("feed:")}
        return {self.feed_of[x]}

    def tier(self, node: str) -> str:  # §6: highest downstream criticality; none → L
        crits = {self.crit[r] for r in self.downstream_rules(node)}
        return next((TIER[c] for c in ("high", "medium") if c in crits), "L")
