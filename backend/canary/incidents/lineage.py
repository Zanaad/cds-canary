from collections import defaultdict

from canary.rules.schema import Rule
from canary.terminology.registry import Registry

FEED_OF_SYSTEM = {"LOINC": "lab", "RXNORM": "pharmacy"}
FEED_OF_KIND = {"lab_result": "lab", "med_active": "pharmacy", "med_order": "pharmacy"}
TIER = {"high": "H", "medium": "M", "low": "L"}


class Lineage:  # feed → code → valueset → concept → rule (§8)
    def __init__(self, rules: list[Rule], registry: Registry):
        self.crit = {r.id: r.criticality for r in rules}
        self.feed_of = {
            c: FEED_OF_SYSTEM[vs.codes[0].split(":", 1)[0]]
            for c, vs in registry.active.items()
        }
        self.down: dict[str, set[str]] = defaultdict(set)
        for r in rules:
            self.down[f"rule:{r.id}"].add(r.id)
            concepts = {r.trigger.concept} | {
                getattr(c, "concept", None) for c in r.conditions
            }
            for c in concepts - {None}:
                self.down[f"concept:{c}"].add(r.id)
                self.down[f"valueset:{c}"].add(r.id)
                for code in registry.active[c].codes:
                    self.down[f"feed:{FEED_OF_SYSTEM[code.split(':', 1)[0]]}"].add(r.id)
            if r.trigger.concept is None:
                self.down[f"feed:{FEED_OF_KIND.get(r.trigger.event_kind, 'adt')}"].add(
                    r.id
                )

    def downstream_rules(self, node: str) -> set[str]:
        return self.down.get(node, set())

    def tier(self, node: str) -> str:  # §6: highest downstream criticality; none → L
        crits = {self.crit[r] for r in self.downstream_rules(node)}
        return next((TIER[c] for c in ("high", "medium") if c in crits), "L")
