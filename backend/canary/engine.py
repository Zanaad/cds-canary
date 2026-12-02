from collections.abc import Iterator
from heapq import heappop, heappush

from canary.detect.manager import Detectors
from canary.incidents.lineage import Lineage
from canary.metrics.buckets import SLOT, Buckets
from canary.models import NormalizedEvent, RuleEvaluation
from canary.pipeline.normalizer import normalize
from canary.rules.engine import RuleEngine
from canary.rules.schema import load_rules
from canary.sim.generator import Generator
from canary.terminology.registry import Registry


class Engine:
    def __init__(
        self,
        seed: int,
        warmup_days: int = 28,
        thresholds: dict[str, float] | None = None,
    ):
        self.gen = Generator(seed)
        self.registry = Registry.load()
        rules = load_rules(self.registry)
        self.rules = RuleEngine(rules)
        self.buckets = Buckets([r.id for r in rules], list(self.registry.active))
        self.detectors = Detectors(
            self.buckets,
            Lineage(rules, self.registry),
            rules,
            warmup_days * 96,
            thresholds,
        )
        self.queue: list[
            tuple[int, int, object]
        ] = []  # §3 ingest queue: (ingest_time, seq, event)
        self.now = 0
        self.events = 0

    def run(self, until: int) -> Iterator[tuple[NormalizedEvent, list[RuleEvaluation]]]:
        while (
            self.gen.hour * 60 < until
        ):  # event_time <= ingest_time, so these hours cover every release
            for ev in self.gen.batch():
                heappush(self.queue, (ev.ingest_time, ev.seq, ev))
        while self.queue and self.queue[0][0] < until:
            _, _, raw = heappop(self.queue)
            self._seal_until(raw.ingest_time)
            if (
                raw.ingest_time // 360 > self.now // 360
            ):  # prune patient state every 6 h
                self.rules.patients.prune(raw.ingest_time)
            self.now = raw.ingest_time
            ev = normalize(raw, self.registry)
            evals = self.rules.process(ev)
            self.buckets.observe(ev, evals)
            self.events += 1
            yield ev, evals
        self._seal_until(until)
        self.now = until

    def _seal_until(
        self, t: int
    ) -> None:  # close every slot that ends at or before t, then run its detectors
        while (self.buckets.slot + 1) * SLOT <= t:
            self.detectors.on_seal(self.buckets.seal())
