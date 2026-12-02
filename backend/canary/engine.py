from collections.abc import Iterator
from heapq import heappop, heappush

from canary.models import NormalizedEvent, RuleEvaluation
from canary.pipeline.normalizer import normalize
from canary.rules.engine import RuleEngine
from canary.rules.schema import load_rules
from canary.sim.generator import Generator
from canary.terminology.registry import Registry


class Engine:
    def __init__(self, seed: int):
        self.gen = Generator(seed)
        self.registry = Registry.load()
        self.rules = RuleEngine(load_rules(self.registry))
        self.queue: list[
            tuple[int, int, object]
        ] = []  # §3 ingest queue: (ingest_time, seq, event)
        self.now = 0

    def run(self, until: int) -> Iterator[tuple[NormalizedEvent, list[RuleEvaluation]]]:
        while (
            self.gen.hour * 60 < until
        ):  # event_time <= ingest_time, so these hours cover every release
            for ev in self.gen.batch():
                heappush(self.queue, (ev.ingest_time, ev.seq, ev))
        while self.queue and self.queue[0][0] < until:
            _, _, raw = heappop(self.queue)
            if raw.ingest_time // 60 > self.now // 60:
                self.rules.patients.prune(raw.ingest_time)
            self.now = raw.ingest_time
            ev = normalize(raw, self.registry)
            yield ev, self.rules.process(ev)
        self.now = until
