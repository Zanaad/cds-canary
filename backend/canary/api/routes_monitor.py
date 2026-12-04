import json
from collections import Counter

import numpy as np
from fastapi import APIRouter, Query, Request
from scipy.stats import poisson

from canary.api import Engine, fault_timeline, live, require, runner
from canary.detect.config import content_hash
from canary.detect.poisson import LN10
from canary.eval.report import RESULTS
from canary.incidents.lineage import FEED_OF_SYSTEM, RANK
from canary.metrics.buckets import FEEDS, RING, SLOT

router = APIRouter(prefix="/api")
WINDOW = Query(72, ge=1, le=336)  # §6 charts: ≤ 336 points


def _hours(
    eng: Engine, n: int
) -> list[int]:  # sealed slots that end the last n complete hours, oldest first
    last = eng.buckets.slot - 1
    last -= (last + 1) % 4
    return [k for k in range(last - 4 * (n - 1), last + 1, 4) if k >= 3]


def _how(k: int) -> int:
    return ((k + 1) // 4 - 1) % 168


def _band(lam: float) -> list[int]:  # Poisson 2.5–97.5%
    return [int(poisson.ppf(0.025, lam)), int(poisson.ppf(0.975, lam))]


def _active(eng: Engine, node: str) -> list[str]:
    return sorted({s.detector for s in eng.detectors.signals
                   if f"{s.scope_type}:{s.scope_id}" == node and eng.detectors.is_active(s.signal_id)})  # fmt: skip


@router.get("/overview")
async def overview(request: Request) -> dict:
    async with live(request) as eng:
        b, open_ = eng.buckets, eng.incidents.open()
        fw = b.window(b.feed, b.slot - 1)
        started = [s for s in eng.faults.specs.values() if s.start_sim_min <= eng.now]
        return {
            "sim_min": eng.now,
            "rules_by_status": Counter(
                eng.incidents.rule_status(r.id) for r in eng.rules.current
            ),
            "open_incidents_by_severity": Counter(i.severity for i in open_),
            "events_last_hour": int(fw[:, 0].sum()),
            "events_total": eng.events,
            "active_faults": [s.model_dump() for s in eng.faults.active.values()],
            "last_detection_latency": fault_timeline(eng, started[-1])
            if started
            else None,
            "detector_failure": runner(request).error,
        }


@router.get("/rules")
async def rules(request: Request) -> list[dict]:
    async with live(request) as eng:
        b, B, k = eng.buckets, eng.detectors.base, eng.buckets.slot - 1
        day = b.window(b.rule, k, 96)
        out = []
        for r in eng.rules.current:
            i = b.rules[r.id]
            slots = np.arange(max(0, k - RING + 1), k + 1)
            fired_at = np.nonzero(b.rule[i, 1, slots % RING])[0]
            eligible = int(day[i, 0] - day[i, 2] - day[i, 3])
            out.append({
                "id": r.id, "name": r.name, "version": r.version, "criticality": r.criticality,
                "status": eng.incidents.rule_status(r.id),
                "fired_24h": int(day[i, 1]), "expected_24h": round(float(sum(B.fired[i, _how(k - 4 * h)] for h in range(24))), 2),
                "ratio_24h": round(day[i, 1] / eligible, 4) if eligible else None, "baseline_ratio": round(float(B.p_ratio[i]), 4),
                "errors_24h": int(day[i, 2]), "skipped_24h": int(day[i, 3]),
                "last_fired_sim_min": int(slots[fired_at[-1]] + 1) * SLOT if fired_at.size else None,
            })  # fmt: skip
        return out


@router.get("/rules/{rule_id}")
async def rule(request: Request, rule_id: str) -> dict:
    async with live(request) as eng:
        r = require(
            next((x for x in eng.rules.current if x.id == rule_id), None), "rule"
        )
        det, node = eng.detectors, f"rule:{rule_id}"
        st = det.out[rule_id]
        state = {
            name: {"S": round(c.S, 3), "h": det._thr(name, node)}
            for name, c in (
                ("cusum_up", st.counts.up),
                ("cusum_down", st.counts.down),
                ("ratio_up", st.ratio_up),
                ("ratio_down", st.ratio_down),
            )
        }
        state["silence"] = {
            "S": round(st.silence.Lambda / LN10, 3),
            "h": det._thr("silence", node),
        }
        incs = [
            i.incident_id
            for i in eng.incidents.incidents.values()
            if rule_id in i.affected_rules + i.at_risk_rules
        ]
        return r.model_dump() | {
            "status": eng.incidents.rule_status(rule_id), "active_signals": _active(eng, node), "incidents": incs,
            "detectors": state, "lineage": sorted(eng.lineage.up[rule_id], key=lambda n: RANK[n.split(":", 1)[0]]),
        }  # fmt: skip


@router.get("/rules/{rule_id}/timeseries")
async def rule_timeseries(
    request: Request, rule_id: str, window_hours: int = WINDOW
) -> dict:
    async with live(request) as eng:
        b, B = eng.buckets, eng.detectors.base
        i = require(b.rules.get(rule_id), "rule")
        points = []
        for k in _hours(eng, window_hours):
            w, lam = b.window(b.rule, k)[i], float(B.fired[i, _how(k)])
            points.append({"sim_min": (k + 1) * SLOT, "fired": int(w[1]), "expected": round(lam, 3), "band": _band(lam),
                           "eligible": int(w[0] - w[2] - w[3]), "errors": int(w[2] + w[3])})  # fmt: skip
        since = points[0]["sim_min"] - 60 if points else eng.now
        node = f"rule:{rule_id}"
        markers = [
            {
                "sim_min": s.sim_min,
                "kind": "signal",
                "label": f"{s.detector} {s.direction}",
                "severity": s.severity_hint,
            }
            for s in eng.detectors.signals
            if f"{s.scope_type}:{s.scope_id}" == node and s.sim_min >= since
        ]
        markers += [
            {
                "sim_min": c["sim_min"],
                "kind": "config",
                "label": f"v{c['version']} {c['kind']}",
            }
            for c in eng.config.changes
            if c["node"] == node and c["sim_min"] >= since
        ]
        markers += [
            {
                "sim_min": i.opened_sim_min,
                "kind": "incident",
                "label": i.incident_id,
                "severity": i.severity,
            }
            for i in eng.incidents.incidents.values()
            if rule_id in i.affected_rules + i.at_risk_rules
            and i.opened_sim_min >= since
            and not i.merged_into
        ]
        markers += [{"sim_min": e["sim_min"], "kind": "fault", "label": f"{e['fault']['type']} {e['action']}"}
                    for e in eng.applied if e["sim_min"] >= since]  # fmt: skip
        return {
            "rule_id": rule_id,
            "points": points,
            "markers": sorted(markers, key=lambda m: m["sim_min"]),
        }


@router.get("/rules/{rule_id}/versions")
async def rule_versions(request: Request, rule_id: str) -> list[dict]:
    async with live(request) as eng:
        versions = require(eng.rules.versions.get(rule_id), "rule")
        changes = {
            c["version"]: c
            for c in eng.config.changes
            if c["node"] == f"rule:{rule_id}"
        }
        return [
            {"version": v.version, "hash": content_hash(v), "kind": changes.get(v.version, {}).get("kind", "initial"),
             "sim_min": changes.get(v.version, {}).get("sim_min"), "content": v.model_dump()}
            for v in versions
        ]  # fmt: skip


@router.get("/concepts/{concept}/timeseries")
async def concept_timeseries(
    request: Request, concept: str, window_hours: int = WINDOW
) -> dict:
    async with live(request) as eng:
        b, B = eng.buckets, eng.detectors.base
        i = require(b.concepts.get(concept), "concept")
        points = []
        for k in _hours(eng, window_hours):
            w, lam = b.window(b.concept, k)[i], float(B.volume[i, _how(k)])
            points.append({"sim_min": (k + 1) * SLOT, "volume": int(w[0]), "expected": round(lam, 3), "band": _band(lam),
                           "nulls": int(w[1]), "unit_bad": int(w[2]), "implausible": int(w[3])})  # fmt: skip
        return {
            "concept": concept,
            "points": points,
            "active_signals": _active(eng, f"concept:{concept}"),
        }


@router.get("/feeds")
async def feeds(request: Request) -> list[dict]:
    async with live(request) as eng:
        b, k = eng.buckets, eng.buckets.slot - 1
        fw = b.window(b.feed, k)
        return [
            {"feed": f, "events_last_hour": int(fw[i, 0]), "unmapped_last_hour": int(fw[i, 2]),
             "lag_p95": None if np.isnan(p := b.lag_p95[i, k % RING]) else float(p),
             "last_ingest": b.last_ingest[i], "active_signals": _active(eng, f"feed:{f}")}
            for f, i in b.feeds.items()
        ]  # fmt: skip


@router.get("/lineage")
async def lineage(request: Request) -> dict:
    async with live(request) as eng:
        lin, edges = eng.lineage, set()
        for c, vs in eng.registry.active.items():
            for code in vs.codes:
                edges |= {(f"feed:{FEED_OF_SYSTEM[code.split(':', 1)[0]]}", f"code:{code}"),
                          (f"code:{code}", f"valueset:{c}")}  # fmt: skip
            edges.add((f"valueset:{c}", f"concept:{c}"))
        for r in eng.rules.current:
            edges |= {
                (n, f"rule:{r.id}") for n in lin.up[r.id] if n.startswith("concept:")
            }
            if r.trigger.concept is None:
                edges |= {
                    (n, f"rule:{r.id}") for n in lin.up[r.id] if n.startswith("feed:")
                }
        names = {n for e in edges for n in e} | {f"feed:{f}" for f in FEEDS}
        nodes = [
            {"id": n, "type": n.split(":", 1)[0], "tier": lin.tier(n)}
            for n in sorted(names)
        ]
        return {"nodes": nodes, "edges": [list(e) for e in sorted(edges)]}


@router.get("/eval/latest")
def eval_latest() -> dict:  # written by `make eval`; needs no replay
    require(RESULTS.exists() or None, "evaluation: run make eval")
    return json.loads(RESULTS.read_text())
