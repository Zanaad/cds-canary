from dataclasses import dataclass, field

from canary.incidents.lineage import RANK, Lineage
from canary.incidents.policy import EVIDENCE, population_shift
from canary.models import Incident, Signal

WINDOW = 180  # §8: join incidents updated within this many sim-min
ATTRIBUTE = 120  # unmapped/novel ↔ volume-down attribution window
RESOLVE = 120  # all attached detectors normal this long → auto-resolve
DEFICIT = 3.0  # −log10 p of a concept's 60-min volume shortfall that attributes unmapped codes to it
FEED_WIDE = {"feed_silence", "lag", "feed_volume"}
WAITS = {
    "unmapped",
    "novel_code",
}  # feed-scoped; no downstream rules until attributed to a concept
SEV = {"NOTICE": 0, "SEV3": 1, "SEV2": 2, "SEV1": 3}


@dataclass
class Track:
    nodes: dict[str, str | None] = field(
        default_factory=dict
    )  # signal id -> attributed node (None: not yet)
    absorbing: str | None = (
        None  # feed of a feed-wide root: all that feed's signals join (§8)
    )
    waiting: str | None = (
        None  # feed whose unattributed unmapped/novel signals this holds
    )
    abnormal: int = 0  # last sim_min any attached detector was active


class IncidentManager:
    """§8 correlation, root, severity and lifecycle. Reads signals and detector state only, never faults."""

    def __init__(self, det, lineage: Lineage):
        self.det, self.lin = det, lineage
        self.incidents: dict[str, Incident] = {}
        self.track: dict[str, Track] = {}
        self.signals: dict[str, Signal] = {}
        self.seen = 0

    def update(self, t: int) -> None:  # once per 15-min boundary
        for s in self.det.signals[self.seen :]:
            self.signals[s.signal_id] = s
            self._route(s)
        self.seen = len(self.det.signals)
        for inc in self.open():
            tr = self.track[inc.incident_id]
            if any(self.det.is_active(sid) for sid in inc.signal_ids):
                tr.abnormal = t
            elif t - tr.abnormal >= RESOLVE:
                self._close(inc, t)

    def open(self) -> list[Incident]:
        return [i for i in self.incidents.values() if i.status != "resolved"]

    def set_status(self, incident_id: str, status: str, t: int) -> Incident:
        inc = self.incidents[incident_id]
        if status == "resolved":
            self._close(inc, t)
        else:
            inc.status, inc.updated_sim_min = status, t
        return inc

    def _route(self, s: Signal) -> None:
        node, t = f"{s.scope_type}:{s.scope_id}", s.sim_min
        unattributed = False
        if s.detector in WAITS and s.scope_type == "feed":
            concept = self._attribute(s)
            unattributed = concept is None
            node = f"feed:{s.scope_id}" if unattributed else f"concept:{concept}"
        feeds = self.lin.feeds_of(node)
        live = self.open()
        if inc := next(
            (i for i in live if self.track[i.incident_id].absorbing in feeds), None
        ):
            return self._attach(inc, s, node)
        if unattributed:
            if inc := next(
                (i for i in live if self.track[i.incident_id].waiting == s.scope_id),
                None,
            ):
                return self._attach(inc, s, None)
            if SEV[s.severity_hint] >= 2:
                self._new(s, None, "malfunction", waiting=s.scope_id)
            return
        if (
            s.detector == "volume"
            and s.direction == "down"
            and s.scope_type == "concept"
        ):
            feed = self.lin.feed_of[s.scope_id]
            for inc in live:
                tr = self.track[inc.incident_id]
                if (
                    tr.waiting == feed and t - inc.opened_sim_min <= ATTRIBUTE
                ):  # unmapped first: re-root (§8)
                    tr.nodes = {sid: n or node for sid, n in tr.nodes.items()}
                    tr.waiting = None
                    return self._attach(inc, s, node)
        if (
            s.detector in FEED_WIDE
        ):  # always a feed-root incident, never folded into a rule incident
            if SEV[s.severity_hint] >= 2:
                self._absorb(self._new(s, node, "malfunction", absorbing=s.scope_id), t)
            return
        rules = self.lin.downstream_rules(node)
        for inc in sorted(live, key=lambda i: -self._last(i)):
            if t - self._last(inc) <= WINDOW and rules & self._rules(inc):
                return self._attach(inc, s, node)
        if SEV[s.severity_hint] < 2:
            return  # SEV3 only attaches as evidence (§7)
        kind = (
            "population_shift_notice"
            if population_shift(self.det, self.lin, s)
            else "malfunction"
        )
        self._new(s, node, kind)

    def _last(
        self, inc: Incident
    ) -> int:  # last update, or last time a detector of it was still active
        return max(inc.updated_sim_min, self.track[inc.incident_id].abnormal)

    def _absorb(self, inc: Incident, t: int) -> None:
        """§8 merge: recent open incidents whose signals are all on the new feed root's nodes."""
        feed = self.track[inc.incident_id].absorbing
        for other in self.open():
            tr = self.track[other.incident_id]
            nodes = {sid: n or f"feed:{tr.waiting}" for sid, n in tr.nodes.items()}
            if other is inc or t - self._last(other) > WINDOW:
                continue
            if all(feed in self.lin.feeds_of(n) for n in nodes.values()):
                for sid in other.signal_ids:
                    self._attach(inc, self.signals[sid], nodes[sid])
                other.merged_into = inc.incident_id
                self._close(other, t)

    def _attribute(self, s: Signal) -> str | None:
        """§8: the concept this feed's unmapped/novel signals were already attributed to in an open incident,
        else the same-feed concept with a volume-down signal within 2 h whose missing volume is closest."""
        for inc in self.open():
            for sid, n in self.track[inc.incident_id].nodes.items():
                x = self.signals[sid]
                if (
                    n
                    and n.startswith("concept:")
                    and x.detector in WAITS
                    and x.scope_id == s.scope_id
                ):
                    return n.split(":", 1)[1]
        best = None
        for x in self.signals.values():
            if (x.detector == "volume" and x.direction == "down" and x.scope_type == "concept"
                    and self.lin.feed_of[x.scope_id] == s.scope_id and abs(s.sim_min - x.sim_min) <= ATTRIBUTE):  # fmt: skip
                gap = abs((x.expected or 0) - (x.observed or 0) - (s.observed or 0))
                if best is None or gap < best[0]:
                    best = (gap, x.scope_id)
        if (
            best is None
        ):  # no volume signal yet: a significant 60-min volume shortfall (TECHNICAL_DESIGN.md §8)
            for c, f in self.lin.feed_of.items():
                obs, exp, s_down = (
                    self.det.volume_drop(c) if f == s.scope_id else (0, 0.0, 0.0)
                )
                gap = abs(exp - obs - (s.observed or 0))
                if s_down >= DEFICIT and (best is None or gap < best[0]):
                    best = (gap, c)
        return best and best[1]

    def _rules(self, inc: Incident) -> set[str]:
        nodes = self.track[inc.incident_id].nodes.values()
        return set().union(*(self.lin.downstream_rules(n) for n in nodes if n))

    def _new(self, s: Signal, node: str | None, kind: str, **track) -> Incident:
        inc = Incident(
            incident_id=f"I{len(self.incidents) + 1:05d}", kind=kind, severity=s.severity_hint, title="",
            root_node="", opened_sim_min=s.sim_min, updated_sim_min=s.sim_min,
        )  # fmt: skip
        self.incidents[inc.incident_id] = inc
        self.track[inc.incident_id] = Track(abnormal=s.sim_min, **track)
        self._attach(inc, s, node)
        return inc

    def _attach(self, inc: Incident, s: Signal, node: str | None) -> None:
        tr = self.track[inc.incident_id]
        tr.nodes[s.signal_id] = node
        if s.signal_id not in inc.signal_ids:
            inc.signal_ids.append(s.signal_id)
        inc.updated_sim_min = max(inc.updated_sim_min, s.sim_min)
        if inc.kind == "population_shift_notice" and s.detector in EVIDENCE:
            inc.kind = "malfunction"  # §7: converted, same id
        self._refresh(inc)

    def _refresh(self, inc: Incident) -> None:
        tr = self.track[inc.incident_id]
        sigs = [self.signals[sid] for sid in inc.signal_ids]
        nodes = [n or f"feed:{tr.waiting}" for n in tr.nodes.values()]
        inc.root_node = min(
            nodes, key=lambda n: RANK[n.split(":", 1)[0]]
        )  # ties: earliest signal
        rules = {s.scope_id for s in sigs if s.scope_type == "rule"}
        inc.affected_rules = sorted(rules)
        inc.at_risk_rules = sorted(self.lin.downstream_rules(inc.root_node) - rules)
        inc.affected_concepts = sorted(
            {
                n.split(":", 1)[1]
                for n in nodes
                if n.split(":")[0] in ("concept", "valueset")
            }
        )
        inc.affected_feeds = sorted(
            {s.scope_id for s in sigs if s.scope_type == "feed"}
        )
        if inc.kind == "population_shift_notice":
            inc.severity = "NOTICE"
        else:
            sev = max(
                (s.severity_hint for s in sigs if s.severity_hint != "NOTICE"),
                key=SEV.get,
                default="SEV3",
            )
            if any(self._critical(s) for s in sigs):
                sev = "SEV1"  # §8: a high-criticality rule silenced or storming
            inc.severity = sev
        first = next((s for s in sigs if SEV[s.severity_hint] >= 2), sigs[0])
        inc.title = f"{first.detector.replace('_', ' ').capitalize()} on {inc.root_node.split(':', 1)[1]}"

    def _critical(self, s: Signal) -> bool:
        if s.scope_type != "rule" or self.lin.crit[s.scope_id] != "high":
            return False
        return s.detector == "silence" or (
            s.direction == "up" and (s.observed or 0) >= 5 * (s.expected or 0) > 0
        )

    def _close(self, inc: Incident, t: int) -> None:
        inc.status, inc.resolved_sim_min, inc.updated_sim_min = (
            "resolved",
            t,
            max(inc.updated_sim_min, t),
        )

    def rule_status(self, rule_id: str) -> str:  # §8, first match wins
        live = self.open()
        malfunction = [i for i in live if i.kind == "malfunction"]
        if any(rule_id in i.affected_rules for i in malfunction):
            return "MALFUNCTION"
        if any(rule_id in i.at_risk_rules for i in malfunction):
            return "AT_RISK"
        sev3 = any(s.scope_type == "rule" and s.scope_id == rule_id and s.severity_hint == "SEV3"
                   and self.det.is_active(s.signal_id) for s in self.signals.values())  # fmt: skip
        notice = any(
            rule_id in i.affected_rules
            for i in live
            if i.kind == "population_shift_notice"
        )
        return "DEGRADED" if sev3 or notice else "HEALTHY"
