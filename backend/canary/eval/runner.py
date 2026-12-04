"""`python -m canary.eval.runner`: §14 evaluation on seeds 101–120 (never used for tuning or training)."""

import argparse
import json
import math
import os
import pickle
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from threadpoolctl import threadpool_limits

from canary.ai import classifier, rules_baseline
from canary.ai.train import snapshot
from canary.engine import Engine
from canary.eval import report
from canary.pipeline.faults import CATALOG, sample
from canary.settings import settings
from canary.sim.hospital import DAY
from canary.sim.rng import rng

RAW = Path(settings.db_path).parent / "eval-raw.json"
TYPES = list(CATALOG)  # 8 faults + the CENSUS_SURGE control


class Watch:
    """Every firing of a run, plus the §14 comparators: SPC c-chart on daily counts and "no firing in 24 h"."""

    def __init__(self, eng: Engine):
        B, b = eng.detectors.base, eng.buckets
        self.cbar = {
            r: float(B.fired[i].sum()) / 7 for r, i in b.rules.items()
        }  # expected firings per day
        self.last = dict.fromkeys(self.cbar, eng.now)
        self.today: Counter = Counter()
        self.days: dict[str, list[int]] = {r: [] for r in self.cbar}
        self.on: set[tuple[str, str]] = set()
        self.alarms: list[
            tuple[int, str, str]
        ] = []  # (sim_min, method, rule), rising edges only
        self.fired: dict[tuple[str, int], int] = {}  # (rule, event seq) -> sim_min

    def run(self, eng: Engine, until: int) -> None:
        while eng.now < until:
            t = min(until, (eng.now // 60 + 1) * 60)
            for _, evals in eng.run(t):
                for e in evals:
                    if e.outcome == "fired":
                        self.fired.setdefault((e.rule_id, e.event_seq), e.sim_min)
                        self.today[e.rule_id] += 1
                        self.last[e.rule_id] = e.sim_min
            if t % 60 == 0:
                for r in self.cbar:
                    self._set("naive", r, t - self.last[r] >= DAY, t)
            if t % DAY == 0:
                for r, c in self.cbar.items():
                    self.days[r].append(self.today[r])
                    self._set("spc", r, special_cause(self.days[r], c), t)
                self.today = Counter()

    def _set(self, method: str, rule: str, cond: bool, t: int) -> None:
        if cond and (method, rule) not in self.on:
            self.alarms.append((t, method, rule))
        (self.on.add if cond else self.on.discard)((method, rule))


def special_cause(xs: list[int], c: float) -> bool:
    """Western Electric tests on a c-chart (σ = √c̄): 1 beyond 3σ, 2 of 3 beyond 2σ, 4 of 5 beyond 1σ, 8 on one side."""
    if c <= 0:
        return False
    for sign in (1, -1):
        z = [sign * (x - c) / math.sqrt(c) for x in xs[-8:]]
        if (
            (z and z[-1] > 3)
            or sum(v > 2 for v in z[-3:]) >= 2
            or sum(v > 1 for v in z[-5:]) >= 4
        ):
            return True
        if len(z) == 8 and all(v > 0 for v in z):
            return True
    return False


def target(eng: Engine, spec) -> str:
    """The lineage node a fault breaks (ground truth: evaluation only)."""
    p = spec.params
    match spec.type:
        case "THRESHOLD_MUTATION":
            return f"rule:{p['rule']}"
        case "TERMINOLOGY_DRIFT":
            return "valueset:" + next(
                c for c, vs in eng.registry.active.items() if p["code"] in vs.codes
            )
        case "FEED_INTERRUPTION" if p["concept"] is None:
            return f"feed:{p['feed']}"
        case "LATENCY" | "PARTIAL_INGESTION":
            return f"feed:{p['feed']}"
        case "CENSUS_SURGE":
            return "feed:adt"
    return f"concept:{p['concept']}"


def matches(lin, node: str, inc) -> bool:
    """§14 matching lineage: the incident touches the broken node, or a feed-wide incident covers it."""
    nodes = {inc.root_node, *(f"concept:{c}" for c in inc.affected_concepts),
             *(f"valueset:{c}" for c in inc.affected_concepts), *(f"rule:{r}" for r in inc.affected_rules),
             *(f"feed:{f}" for f in inc.affected_feeds)}  # fmt: skip
    kind, x = node.split(":", 1)
    if kind == "feed":
        return any(x in lin.feeds_of(n) for n in nodes)
    if kind == "rule":
        return node in nodes or inc.root_node in lin.up[x]
    return (
        bool({f"concept:{x}", f"valueset:{x}"} & nodes)
        or inc.root_node == f"feed:{lin.feed_of[x]}"
    )


def period(sim_min: int) -> str:
    m = sim_min % DAY
    return (
        "peak 04-08"
        if 240 <= m < 480
        else "day 08-22"
        if 480 <= m < 1320
        else "night 22-04"
    )


def run_seed(args: tuple[int, int, int]) -> dict:
    seed, healthy_days, fault_hours = args
    snap = snapshot(seed)
    eng: Engine = pickle.loads(snap)
    start = eng.now
    twin = Watch(eng)
    twin.run(eng, start + healthy_days * DAY)
    incs = [i for i in eng.incidents.incidents.values() if i.opened_sim_min >= start]
    healthy = {"seed": seed, "days": healthy_days,
               "malfunction": sum(i.kind == "malfunction" for i in incs),
               "notices": sum(i.kind == "population_shift_notice" for i in incs),
               **{m: sum(a[1] == m for a in twin.alarms) for m in ("spc", "naive")}}  # fmt: skip
    runs = []
    for i, ftype in enumerate(TYPES):
        r = rng(seed, "eval", i)
        eng = pickle.loads(snap)
        onset = (
            start + DAY + 15 * int(r.integers(96))
        )  # §14: live day 2, random 15-min boundary
        w = Watch(eng)
        w.run(eng, onset - 15)
        spec = eng.inject(ftype, sample(ftype, r), source="scenario", start=onset)
        node, end = target(eng, spec), onset + fault_hours * 60
        w.run(eng, end)
        lin = eng.lineage
        found = sorted(
            (x for x in eng.incidents.incidents.values() if x.opened_sim_min >= onset),
            key=lambda x: x.opened_sim_min,
        )
        mal = [x for x in found if x.kind == "malfunction"]
        hit = next((x for x in mal if matches(lin, node, x)), None)
        detect = None if hit is None else hit.opened_sim_min - onset
        stop = end if hit is None else hit.opened_sim_min
        tw = {k for k, t in twin.fired.items() if onset <= t < stop}
        fw = {k for k, t in w.fired.items() if onset <= t < stop}
        rules = lin.downstream_rules(node)
        first = {m: next((t - onset for t, mm, rr in w.alarms if mm == m and t >= onset and rr in rules), None)
                 for m in ("spc", "naive")}  # fmt: skip
        row = {"seed": seed, "type": ftype, "params": spec.params, "target": node, "onset": onset,
               "period": period(onset), "detect_min": detect, "other_incidents": len(mal) - (hit is not None),
               "notices": len(found) - len(mal), "malfunction": len(mal), "missed": len(tw - fw),
               "spurious": len(fw - tw), "spc_min": first["spc"], "naive_min": first["naive"]}  # fmt: skip
        while hit is not None and hit.merged_into:
            hit = eng.incidents.incidents[hit.merged_into]
        if hit is not None and (f := eng.triage_features.get(hit.incident_id)):
            row["triage_model"] = classifier.triage(f)["top_cause"]
            row["triage_table"] = rules_baseline.triage(f)["top_cause"]
        runs.append(row)
    return {"healthy": healthy, "runs": runs}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", default="101-120")
    ap.add_argument("--jobs", type=int, default=os.cpu_count())
    ap.add_argument(
        "--quick",
        action="store_true",
        help="3 healthy days, 24 h faults; prints instead of writing",
    )
    a = ap.parse_args()
    lo, hi = map(int, a.seeds.split("-"))
    days, hours = (3, 24) if a.quick else (14, 72)
    eng: Engine = pickle.loads(
        snapshot(lo)
    )  # throughput: one bare engine, timed alone before the parallel runs
    e0, t0 = eng.events, time.perf_counter()
    for _ in eng.run(eng.now + 7 * DAY):
        pass
    speed = {
        "seed": lo,
        "days": 7,
        "events": eng.events - e0,
        "seconds": time.perf_counter() - t0,
    }
    with ProcessPoolExecutor(
        a.jobs, initializer=threadpool_limits, initargs=(1,)
    ) as pool:  # one BLAS thread per worker; N × N threads thrash
        seeds = list(pool.map(run_seed, [(s, days, hours) for s in range(lo, hi + 1)]))
    model = classifier.load()
    raw = {"seeds": a.seeds, "healthy_days": days, "fault_hours": hours, "results": seeds, "throughput": speed,
           "model": model["version"] if model else "none (decision table)"}  # fmt: skip
    if a.quick:
        print(report.markdown(report.build(raw)))
        return
    RAW.parent.mkdir(parents=True, exist_ok=True)
    RAW.write_text(json.dumps(raw))
    report.write(report.build(raw))


if __name__ == "__main__":
    main()
