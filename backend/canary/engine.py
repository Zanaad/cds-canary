from collections import deque
from collections.abc import Iterable, Iterator
from heapq import heappop, heappush

from canary.detect.config import ConfigWatch
from canary.detect.manager import Detectors
from canary.incidents.lineage import Lineage
from canary.incidents.manager import IncidentManager
from canary.metrics.buckets import SLOT, Buckets
from canary.models import FaultSpec, NormalizedEvent, RuleEvaluation
from canary.pipeline.faults import FaultError, Faults, make_spec, mutate, target
from canary.pipeline.normalizer import normalize
from canary.rules.engine import RuleEngine
from canary.rules.schema import load_rules
from canary.sim.generator import Generator
from canary.sim.hospital import DAY
from canary.terminology.registry import Registry

BUFFER = 7 * DAY  # §3 raw buffer for canary diffs


class Engine:
    def __init__(
        self,
        seed: int,
        warmup_days: int = 28,
        calibrating: bool = False,
        journal: Iterable[dict] = (),
    ):
        self.seed = seed
        self.gen = Generator(seed)
        self.registry = Registry.load()
        rules = load_rules(self.registry)
        self.rules = RuleEngine(rules)
        self.buckets = Buckets([r.id for r in rules], list(self.registry.active))
        self.lineage = Lineage(rules, self.registry)
        self.detectors = Detectors(
            self.buckets, self.lineage, rules, warmup_days * 96, calibrating
        )
        self.config = ConfigWatch(self.detectors, rules, self.registry)
        self.incidents = IncidentManager(self.detectors, self.lineage)
        self.faults = Faults(seed)
        self.journal: list[dict] = []  # §7: journal + seed reproduces a run exactly
        self.pending: list[dict] = []
        self.raw: deque = deque()
        self.queue: list[
            tuple[int, int, object]
        ] = []  # §3 ingest queue: (ingest_time, seq, event)
        self.now = 0
        self.events = 0
        for entry in journal:
            self._schedule(
                entry["sim_min"],
                entry["action"],
                FaultSpec.model_validate(entry["fault"]),
            )

    @property
    def live(self) -> bool:
        return self.detectors.base is not None

    # faults (§9)
    def inject(
        self,
        type_: str,
        params: dict | None = None,
        source: str = "ui",
        start: int | None = None,
    ) -> FaultSpec:
        if not self.live:
            raise FaultError(409, "faults are blocked during warm-up")
        start = max(start or 0, self._next_boundary())
        spec = make_spec(
            type_, params or {}, f"F{len(self.faults.specs) + 1:03d}", start, source
        )
        if (
            spec.type == "TERMINOLOGY_DRIFT"
            and self.registry.lookup(*spec.params["code"].split(":", 1)) is None
        ):
            raise FaultError(409, f"{spec.params['code']} is not mapped")
        for other in self.faults.specs.values():
            if other.end_sim_min is None and (other.type, target(other)) == (
                spec.type,
                target(spec),
            ):
                raise FaultError(
                    409, f"{other.fault_id} already targets {target(spec)}"
                )
        self._schedule(start, "apply", spec)
        return spec

    def clear(self, fault_id: str) -> FaultSpec:
        spec = self.faults.specs.get(fault_id)
        if spec is None:
            raise FaultError(404, f"unknown fault {fault_id}")
        if spec.end_sim_min is not None:
            raise FaultError(409, f"{fault_id} is already cleared")
        self._schedule(max(self._next_boundary(), spec.start_sim_min), "clear", spec)
        return spec

    def _next_boundary(self) -> int:
        return (self.now // SLOT + 1) * SLOT

    def _schedule(self, at: int, action: str, spec: FaultSpec) -> None:
        if action == "apply":
            self.faults.specs[spec.fault_id] = spec
        else:
            spec = self.faults.specs[spec.fault_id]
            spec.end_sim_min = at
        self.journal.append(
            {"sim_min": at, "action": action, "fault": spec.model_dump()}
        )
        self.pending.append(
            {"sim_min": at, "action": action, "fault_id": spec.fault_id}
        )
        self.pending.sort(
            key=lambda e: e["sim_min"]
        )  # stable: same-time entries keep journal order
        if (
            spec.type == "CENSUS_SURGE"
        ):  # the generator needs it before it builds the hour (determinism)
            self.gen.surges[spec.fault_id] = [
                spec.start_sim_min,
                spec.end_sim_min,
                spec.params["multiplier"],
            ]

    def _apply_due(self, t: int) -> None:
        while self.pending and self.pending[0]["sim_min"] <= t:
            e = self.pending.pop(0)
            spec = self.faults.specs[e["fault_id"]]
            if e["action"] == "apply":
                self._apply(spec, t)
            else:
                self._restore(spec, t)

    def _apply(self, spec: FaultSpec, t: int) -> None:
        p = spec.params
        if spec.type == "THRESHOLD_MUTATION":
            old = self.rules.versions[p["rule"]][-1]
            self._rule_change(old, mutate(old, p["factor"], old.version + 1), t)
        elif spec.type == "TERMINOLOGY_DRIFT":
            concept = self.registry.lookup(*p["code"].split(":", 1))
            old = self.registry.active[concept]
            codes = [c + str(p["digit"]) if c == p["code"] else c for c in old.codes]
            self._valueset_change(old, self.registry.update(concept, codes=codes), t)
        concept = p.get("concept")
        codes = (
            {tuple(c.split(":", 1)) for c in self.registry.active[concept].codes}
            if concept
            else None
        )
        self.faults.start(spec, codes)

    def _restore(
        self, spec: FaultSpec, t: int
    ) -> None:  # §9: restore = new version with known-good content
        p = spec.params
        if spec.type == "THRESHOLD_MUTATION":
            old = self.rules.versions[p["rule"]][-1]
            good = self.config.known_good(f"rule:{old.id}")
            self._rule_change(
                old, good.model_copy(update={"version": old.version + 1}), t
            )
        elif spec.type == "TERMINOLOGY_DRIFT":
            concept = next(
                c
                for c, v in self.registry.active.items()
                if p["code"] + str(p["digit"]) in v.codes
            )
            good = self.config.known_good(f"valueset:{concept}").model_dump(
                include={"codes", "allowed_units", "plausible_range"}
            )
            self._valueset_change(
                self.registry.active[concept], self.registry.update(concept, **good), t
            )
        self.faults.stop(spec.fault_id)

    def _rule_change(self, old, new, t: int) -> None:
        self.rules.replace(new)
        self.config.changed(
            f"rule:{new.id}", old, new, t, self.raw, self.rules.current, self.registry
        )

    def _valueset_change(self, old, new, t: int) -> None:
        self.config.changed(
            f"valueset:{new.concept}",
            old,
            new,
            t,
            self.raw,
            self.rules.current,
            self.registry,
        )

    # replay
    def run(self, until: int) -> Iterator[tuple[NormalizedEvent, list[RuleEvaluation]]]:
        while (
            self.gen.hour * 60 < until
        ):  # event_time <= ingest_time, so these hours cover every release
            for ev in self.gen.batch():
                heappush(self.queue, (ev.ingest_time, ev.seq, ev))
        while self.queue and self.queue[0][0] < until:
            t, _, raw = heappop(self.queue)
            self._seal_until(t)
            if self.faults.pipeline:
                raw = self.faults.stage(raw)
                if raw is None:
                    continue
                if raw.ingest_time != t:  # delayed by LATENCY
                    heappush(self.queue, (raw.ingest_time, raw.seq, raw))
                    continue
            if t // 360 > self.now // 360:  # prune patient state every 6 h
                self.rules.patients.prune(t)
            self.now = t
            self.raw.append(raw)
            while self.raw[0].ingest_time < t - BUFFER:
                self.raw.popleft()
            ev = normalize(raw, self.registry)
            evals = self.rules.process(ev)
            self.buckets.observe(ev, evals)
            if ev.concept_id is None and ev.code is not None and self.live:
                self.config.unmapped(ev)
            self.events += 1
            yield ev, evals
        self._seal_until(until)
        self.now = until

    def _seal_until(self, t: int) -> None:
        """Close every slot that ends at or before t: detectors, then due faults, then incidents."""
        while (self.buckets.slot + 1) * SLOT <= t:
            k = self.buckets.seal()
            self.detectors.on_seal(k)
            self._apply_due((k + 1) * SLOT)
            self.incidents.update((k + 1) * SLOT)
