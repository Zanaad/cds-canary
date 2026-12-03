import asyncio
import contextlib
import logging
from collections import deque
from collections.abc import Iterable, Iterator
from heapq import heappop, heappush

import numpy as np
from starlette.exceptions import HTTPException

from canary.ai import narrator
from canary.ai.classifier import triage
from canary.ai.features import SNAPSHOT, features
from canary.bus import Bus
from canary.db import Store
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
from canary.settings import settings
from canary.sim.generator import Generator
from canary.sim.hospital import DAY
from canary.terminology.registry import Registry

log = logging.getLogger(__name__)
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
        self.applied: list[dict] = []  # journal entries as they took effect
        self.raw: deque = deque()
        self.queue: list[
            tuple[int, int, object]
        ] = []  # §3 ingest queue: (ingest_time, seq, event)
        self.now = 0
        self.events = 0
        self.triage_features: dict[
            str, dict
        ] = {}  # §10 frozen at open + 60: incident id -> features
        self._triaged: dict[str, tuple] = {}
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
            self.applied.append(
                {"sim_min": t, "action": e["action"], "fault": spec.model_dump()}
            )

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
            self._triage((k + 1) * SLOT)

    def _triage(self, t: int) -> None:
        """§10: triage at open and on new signals, provisional until open + 60 sim-min, then frozen."""
        for inc in self.incidents.open():
            final = t >= inc.opened_sim_min + SNAPSHOT
            key = (len(inc.signal_ids), final)
            if (
                inc.incident_id in self.triage_features
                or self._triaged.get(inc.incident_id) == key
            ):
                continue
            self._triaged[inc.incident_id] = key
            sigs = [self.incidents.signals[s] for s in inc.signal_ids]
            f = features(inc, sigs, self.detectors, self.config.changes)
            inc.triage = {**triage(f), "provisional": not final, "sim_min": t}
            inc.narrative = narrator.narrate(narrator.inputs(inc, sigs, inc.triage))
            if final:
                self.triage_features[inc.incident_id] = f

    def hour_summary(self, k: int) -> dict:
        """Rule/concept/feed totals of the hour that ends with sealed slot k (§11 `bucket`)."""
        b, B = self.buckets, self.detectors.base
        how = ((k + 1) // 4 - 1) % 168
        rw, cw, fw = b.window(b.rule, k), b.window(b.concept, k), b.window(b.feed, k)
        lag = b.lag_p95[:, [(k - i) % len(b.lag_p95[0]) for i in range(4)]]
        return {
            "sim_min": (k + 1) * SLOT,
            "rules": {r: {"fired": int(rw[i, 1]), "expected": round(float(B.fired[i, how]), 3),
                          "eligible": int(rw[i, 0] - rw[i, 2] - rw[i, 3]), "errors": int(rw[i, 2] + rw[i, 3])}
                      for r, i in b.rules.items()},
            "concepts": {c: {"volume": int(cw[i, 0]), "expected": round(float(B.volume[i, how]), 3)}
                         for c, i in b.concepts.items()},
            "feeds": {f: {"total": int(fw[i, 0]), "unmapped": int(fw[i, 2]),
                          "lag_p95": None if np.isnan(lag[i]).all() else float(np.nanmax(lag[i]))}
                      for f, i in b.feeds.items()},
        }  # fmt: skip


SPEEDS = (5, 15, 30, 60, 120, 360)  # sim-min per wall second (§7)
TICK = 0.25  # wall seconds per live step; also caps `tick` at 4/s


class Runner:
    """§7 replay states. The one task that owns the engine: steps run in a worker thread while holding `lock`,
    and API handlers take the same lock, so the event loop never blocks and state is never read mid-step."""

    def __init__(self, bus: Bus, store: Store):
        self.bus, self.store = bus, store
        self.lock = asyncio.Lock()
        self.state, self.speed, self.engine, self.task = "IDLE", 30, None, None
        self.run_id = self.seed = self.scenario_id = self.error = None
        self.progress = 0.0

    def info(self) -> dict:
        return {
            "state": self.state, "run_id": self.run_id, "seed": self.seed, "scenario_id": self.scenario_id,
            "speed": self.speed, "warmup_progress": round(self.progress, 3), "warmup_days": settings.warmup_days,
            "sim_min": self.engine.now if self.engine else None, "error": self.error,
        }  # fmt: skip

    async def start(self, seed: int, scenario_id: str) -> dict:
        self._require("IDLE")
        self.seed, self.scenario_id, self.error, self.progress = (
            seed,
            scenario_id,
            None,
            0.0,
        )
        self.run_id = await asyncio.to_thread(
            self.store.new_run, seed, scenario_id, settings.warmup_days
        )
        self.state = "WARMING_UP"
        self.task = asyncio.create_task(self._main())
        return self._publish_state()

    async def pause(self) -> dict:
        self._require("RUNNING")
        self.state = "PAUSED"
        return self._publish_state()

    async def resume(self) -> dict:
        self._require("PAUSED")
        self.state = "RUNNING"
        return self._publish_state()

    async def reset(self) -> dict:
        if self.state == "IDLE":
            raise HTTPException(409, "nothing to reset")
        if self.task:
            self.task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self.task
        self.state, self.engine, self.task, self.progress = "IDLE", None, None, 0.0
        return self._publish_state()

    def set_speed(self, speed: int) -> dict:
        self.speed = speed
        return self._publish_state()

    def _require(self, state: str) -> None:
        if self.state != state:
            raise HTTPException(409, f"replay is {self.state}, not {state}")

    def _publish_state(self) -> dict:
        info = self.info()
        self.bus.publish("replay.state", info)
        return info

    async def _main(self) -> None:
        try:
            eng = await asyncio.to_thread(Engine, self.seed, settings.warmup_days)
            days = settings.warmup_days
            for d in range(days):  # §7 headless warm-up, one sim-day per thread hop
                await asyncio.to_thread(
                    lambda d=d: [None for _ in eng.run((d + 1) * DAY)]
                )
                self.progress = (d + 1) / days
                self._publish_state()
            self.engine, self.state = eng, "RUNNING"
            self._seen = {
                "applied": 0,
                "journal": 0,
                "changes": 0,
                "signals": 0,
                "incidents": {},
            }
            self._publish_state()
            clock = float(eng.now)
            while True:
                await asyncio.sleep(TICK)
                if self.state != "RUNNING":
                    continue
                clock += self.speed * TICK
                async with self.lock:
                    out = await asyncio.to_thread(self._step, int(clock))
                for event, data in out:
                    self.bus.publish(
                        event, {"run_id": self.run_id, "sim_min": eng.now, **data}
                    )
        except asyncio.CancelledError:
            raise
        except (
            Exception
        ) as e:  # §15: never swallow a detector failure; show it and stop
            log.exception("replay failed")
            self.error, self.state = f"DETECTOR_FAILURE: {e}", "PAUSED"
            self._publish_state()

    def _step(self, until: int) -> list[tuple[str, dict]]:
        """Advance to `until`; return SSE messages and persist what changed (only when a bucket closed)."""
        eng, seen = self.engine, self._seen
        slot0 = eng.buckets.slot
        for _ in eng.run(until):
            pass
        out: list[tuple[str, dict]] = []
        for e in eng.applied[seen["applied"] :]:
            out.append(
                ("fault.applied" if e["action"] == "apply" else "fault.cleared", e)
            )
        sigs = [s.model_dump() for s in eng.detectors.signals[seen["signals"] :]]
        out += [("signal", s) for s in sigs]
        incs = []
        for inc in eng.incidents.incidents.values():
            d, old = inc.model_dump(), seen["incidents"].get(inc.incident_id)
            if d != old:
                kind = (
                    "opened"
                    if old is None
                    else "resolved"
                    if d["status"] == "resolved"
                    else "updated"
                )
                out.append((f"incident.{kind}", d))
                incs.append(d)
                seen["incidents"][inc.incident_id] = d
        buckets = [
            eng.hour_summary(k)
            for k in range(slot0, eng.buckets.slot)
            if (k + 1) % 4 == 0
        ]
        out += [("bucket", b) for b in buckets]
        if eng.buckets.slot > slot0:
            self.store.save(self.run_id, eng.journal[seen["journal"] :], eng.config.changes[seen["changes"] :],
                            sigs, incs, buckets)  # fmt: skip
            seen["journal"], seen["changes"] = len(eng.journal), len(eng.config.changes)
        seen["applied"], seen["signals"] = len(eng.applied), len(eng.detectors.signals)
        out.append(
            ("tick", {"events": eng.events, "speed": self.speed, "state": self.state})
        )
        return out
