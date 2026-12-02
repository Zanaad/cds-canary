from collections import Counter, deque

import numpy as np

from canary.models import NormalizedEvent, RuleEvaluation

SLOT = 15  # §7 contract window, minutes
RING = 35 * 96  # 35 days of slots
FEEDS = ("lab", "pharmacy", "adt")
RULE_F = {"evals": 0, "fired": 1, "errors": 2, "skipped": 3}
CONCEPT_F = {"volume": 0, "nulls": 1, "unit_bad": 2, "implausible": 3}
FEED_F = {
    "total": 0,
    "coded": 1,
    "unmapped": 2,
    "messages": 3,
}  # a lab panel is one message
PSI_SLOTS = 24  # rolling 6 h


class Buckets:
    """15-min counters in ring buffers; 60-min buckets are sums of 4 slots."""

    def __init__(self, rules: list[str], concepts: list[str]):
        self.rules = {r: i for i, r in enumerate(rules)}
        self.concepts = {c: i for i, c in enumerate(concepts)}
        self.feeds = {f: i for i, f in enumerate(FEEDS)}
        self.rule = np.zeros((len(rules), len(RULE_F), RING), np.int32)
        self.concept = np.zeros((len(concepts), len(CONCEPT_F), RING), np.int32)
        self.feed = np.zeros((len(FEEDS), len(FEED_F), RING), np.int32)
        self.lag_p95 = np.full((len(FEEDS), RING), np.nan)
        self.slot = 0  # the open slot
        self.learning = True
        self.last_ingest: list[int | None] = [None] * len(FEEDS)
        self._last_msg: list[tuple | None] = [None] * len(FEEDS)
        self._lags: list[list[int]] = [[] for _ in FEEDS]
        self._novel: list[Counter] = [Counter() for _ in FEEDS]
        self.novel_hist: deque[list[Counter]] = deque(maxlen=4)
        self.values: dict[str, deque[tuple[int, float]]] = {
            c: deque() for c in concepts
        }
        self.warm_values: dict[str, list[float]] = {c: [] for c in concepts}
        self.warm_lags: list[list[int]] = [[] for _ in FEEDS]
        self.warm_codes: list[set[tuple[str, str]]] = [set() for _ in FEEDS]

    def observe(self, ev: NormalizedEvent, evals: list[RuleEvaluation]) -> None:
        s = self.slot % RING
        for e in evals:
            i = self.rules[e.rule_id]
            self.rule[i, 0, s] += 1
            if e.outcome == "fired":
                self.rule[i, 1, s] += 1
            elif e.outcome == "error":
                self.rule[i, 2, s] += 1
            elif e.outcome == "skipped_missing_input":
                self.rule[i, 3, s] += 1
        if ev.attrs.get("historical"):  # §4: never in feed/concept/contract metrics
            return
        f = self.feeds[ev.feed]
        self.feed[f, 0, s] += 1
        self.last_ingest[f] = ev.ingest_time
        if (msg := (ev.encounter_id, ev.ingest_time)) != self._last_msg[f]:
            self.feed[f, 3, s] += 1
            self._last_msg[f] = msg
        self._lags[f].append(ev.ingest_time - ev.event_time)
        if ev.code is not None:
            self.feed[f, 1, s] += 1
            if ev.concept_id is None:
                self.feed[f, 2, s] += 1
            code = (ev.code_system, ev.code)
            if self.learning:
                self.warm_codes[f].add(code)
            elif code not in self.warm_codes[f]:
                self._novel[f][f"{ev.code_system}:{ev.code}"] += 1
        c = self.concepts.get(ev.concept_id)
        if c is None:
            return
        self.concept[c, 0, s] += 1
        if ev.value is None:
            if ev.kind == "lab_result":
                self.concept[c, 1, s] += 1
        elif self.learning:
            self.warm_values[ev.concept_id].append(ev.value)
        else:
            self.values[ev.concept_id].append((self.slot, ev.value))
        if ev.unit_ok is False:
            self.concept[c, 2, s] += 1
        if ev.plausible is False:
            self.concept[c, 3, s] += 1

    def seal(self) -> int:
        k, s = self.slot, self.slot % RING
        for f, lags in enumerate(self._lags):
            if lags:
                lags.sort()
                self.lag_p95[f, s] = lags[
                    (len(lags) - 1) * 95 // 100
                ]  # nearest-rank p95
                if self.learning:
                    self.warm_lags[f].extend(lags)
            self._lags[f] = []
        self.novel_hist.append(self._novel)
        self._novel = [Counter() for _ in FEEDS]
        for q in self.values.values():
            while q and q[0][0] <= k - PSI_SLOTS:
                q.popleft()
        self.slot += 1
        n = self.slot % RING
        self.rule[..., n] = self.concept[..., n] = self.feed[..., n] = 0
        self.lag_p95[:, n] = np.nan
        return k

    def window(self, arr: np.ndarray, last: int, n: int = 4) -> np.ndarray:
        return arr[..., [(last - i) % RING for i in range(n)]].sum(-1)
