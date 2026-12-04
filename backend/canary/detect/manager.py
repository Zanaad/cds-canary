import json
import math
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from scipy.stats import binom

from canary.detect.poisson import LN10, Cusum, Silence, tail
from canary.detect.ratio import BinomialCusum
from canary.incidents.lineage import Lineage
from canary.metrics.baselines import Baselines, learn, psi
from canary.metrics.buckets import RING, SLOT, Buckets
from canary.models import Signal
from canary.rules.schema import Rule

CALIBRATION = Path(__file__).parents[1] / "config" / "calibration.json"
DEFAULTS = {  # §7 defaults; CUSUM h raised from 5 to meet the §14 ARL and surge targets (TECHNICAL_DESIGN.md §7)
    "tail_up": 4.0, "tail_down": 4.0, "silence": 3.0, "cusum_up": 6.5, "cusum_down": 6.5,
    "ratio_up": 8.5, "ratio_down": 8.5, "unmapped": 6.0, "null": 6.0, "exec_errors": 6.0,
    "distribution": 0.25, "feed_silence": 6.0,
}  # fmt: skip
LOG_P = {
    "tail_up",
    "tail_down",
    "silence",
    "unmapped",
    "null",
    "exec_errors",
    "feed_silence",
}
SEV1_IF_HIGH = {
    "exec_errors",
    "unit",
    "unmapped",
    "null",
    "mapping_regression",
    "config_guardrail",
    "config_canary_diff",
}
GUMBEL_Q = 1e-4  # chance that one healthy 14-day run exceeds a threshold


def load_thresholds() -> dict[str, float]:
    return (
        json.loads(CALIBRATION.read_text())["thresholds"]
        if CALIBRATION.exists()
        else {}
    )


def calibrated(runs: list[dict[str, float]]) -> dict[str, float]:
    """Per detector × scope: max(default, §7 rule, Gumbel quantile of the per-run maxima) (TECHNICAL_DESIGN.md §7)."""
    out = {}
    for key in sorted(set().union(*runs)):
        name = key.split("|")[0].removeprefix("volume.")
        m = np.array([r.get(key, 0.0) for r in runs])
        design = m.max() + 1.0 if name in LOG_P else 1.2 * m.max()
        beta = m.std(ddof=1) * np.sqrt(6) / np.pi
        gumbel = m.mean() - 0.5772 * beta - beta * np.log(-np.log1p(-GUMBEL_Q))
        out[key] = round(float(max(DEFAULTS[name], design, gumbel)), 3)
    return out


def binom_s(k: int, n: int, p: float) -> float:  # −log10 P(X ≥ k)
    return float(-binom.logsf(k - 1, n, p) / LN10) if k > 0 else 0.0


def expected_events(lam672: np.ndarray, last: int, k: int) -> float:
    """Expected arrivals in the complete slots after the one holding the last event, up to sealed slot k.
    Partial slots are skipped: arrivals cluster inside slots (05:00 draw), so pro-rating overstates them."""
    return float(sum(lam672[j % 672] for j in range(last // SLOT + 1, k + 1)))


@dataclass
class Counts:  # CUSUM state for one count series
    up: Cusum = field(default_factory=lambda: Cusum(2.0))
    down: Cusum = field(default_factory=lambda: Cusum(0.4))


@dataclass
class Output:
    counts: Counts
    silence: Silence
    ratio_up: BinomialCusum
    ratio_down: BinomialCusum


class Detectors:
    """§7 detectors. Every signal has a key that stays in `active` while its condition holds (edge-triggered)."""

    def __init__(
        self,
        b: Buckets,
        lineage: Lineage,
        rules: list[Rule],
        warm_slots: int,
        calibrating=False,
    ):
        self.b, self.lin, self.rules, self.warm_slots = b, lineage, rules, warm_slots
        self.calibrating = (
            calibrating  # thresholds = ∞: no alarms, so statistics accumulate freely
        )
        self.thresholds = {} if calibrating else load_thresholds()
        self.base: Baselines | None = None
        self.signals: list[Signal] = []
        self.active: set[tuple] = set()
        self.key_of: dict[str, tuple] = {}  # signal id -> its active key
        self.max_stats: dict[str, float] = {}  # calibration input
        self.lag_run = [0] * len(b.feeds)
        self.vol_down: dict[
            str, int
        ] = {}  # concept -> slot of its last volume-down signal

    def on_seal(self, k: int) -> None:
        if self.base is None:
            if k + 1 >= self.warm_slots:
                self._start(k + 1)
            return
        t = (k + 1) * SLOT
        self._contracts(k, t)
        if (k + 1) % 4 == 0:
            self._hourly(k, t)

    def _start(self, n_slots: int) -> None:
        self.base = B = learn(self.b, n_slots)
        self.b.learning = False
        self.out = {
            r.id: Output(
                Counts(),
                Silence(),
                BinomialCusum(B.p_ratio[i], 2.0),
                BinomialCusum(B.p_ratio[i], 0.4),
            )
            for i, r in enumerate(self.rules)
        }
        self.volume = {
            f"concept:{c}": Counts() for c, i in self.b.concepts.items() if B.live[i]
        }
        self.volume |= {
            f"rule:{r.id}": Counts() for r in self.rules if r.trigger.concept is None
        }

    # state shared with config detectors and incidents
    def is_active(self, signal_id: str) -> bool:
        return self.key_of[signal_id] in self.active

    def clear(self, key: tuple) -> None:
        self.active.discard(key)

    def fire(self, key: tuple, cond: bool, det: str, node: str, t: int, stat, thr, direction="none",
             observed=None, expected=None, **details) -> None:  # fmt: skip
        """Raise once when `cond` becomes true; re-arm when it clears."""
        was = key in self.active
        if not cond:
            self.active.discard(key)
            return
        self.active.add(key)
        if was:
            return
        scope_type, scope_id = node.split(":", 1)
        sig = Signal(
            signal_id=f"S{len(self.signals) + 1:06d}", detector=det, scope_type=scope_type, scope_id=scope_id,
            sim_min=t, statistic=round(float(min(stat, 1e6)), 4), threshold=float(thr), direction=direction,
            observed=None if observed is None else float(observed),
            expected=None if expected is None else round(float(expected), 4),
            details=details, severity_hint=self._severity(det, node, direction, observed or 0, expected or 0),
        )  # fmt: skip
        self.signals.append(sig)
        self.key_of[sig.signal_id] = key
        if det == "volume" and direction == "down" and scope_type == "concept":
            self.vol_down[scope_id] = t // SLOT - 1

    def volume_ratio(self, rule_id: str, hours: int = 6) -> float:
        """Observed / expected volume of the rule's volume source (§7) over the last `hours`."""
        b, B, k = self.b, self.base, self.b.slot - 1
        hows = [((k + 1) // 4 - 1 - j) % 168 for j in range(hours)]
        rule = next(r for r in self.rules if r.id == rule_id)
        if rule.trigger.concept is None:  # event-triggered: trigger events
            i = b.rules[rule_id]
            obs, exp = b.window(b.rule, k, 4 * hours)[i, 0], B.evals[i, hows].sum()
        else:
            i = b.concepts[rule.trigger.concept]
            obs, exp = b.window(b.concept, k, 4 * hours)[i, 0], B.volume[i, hows].sum()
        return float(obs / exp) if exp else 1.0

    def volume_drop(self, concept: str) -> tuple[int, float, float]:
        """Concept volume over the last 60 min: observed, expected, −log10 P(X ≤ observed)."""
        b, B, k = self.b, self.base, self.b.slot - 1
        i = b.concepts[concept]
        obs = int(b.window(b.concept, k)[i, 0])
        exp = float(sum(B.volume[i, (j // 4) % 168] for j in range(k - 3, k + 1)) / 4)
        return obs, exp, tail(obs, exp)[1] if exp > 0 else 0.0

    # helpers
    def _on(
        self, *key
    ) -> bool:  # count floors gate raising only; clearing needs the rate back to normal
        return key in self.active

    def _thr(self, name: str, node: str) -> float:
        if self.calibrating:
            return math.inf
        return self.thresholds.get(
            f"{name}|{node}", DEFAULTS[name.removeprefix("volume.")]
        )

    def _stat(self, name: str, node: str, value: float) -> float:
        key = f"{name}|{node}"
        self.max_stats[key] = max(self.max_stats.get(key, 0.0), float(value))
        return self._thr(name, node)

    def _severity(
        self, det: str, node: str, direction: str, x: float = 0, lam: float = 0
    ) -> str:  # §7 table
        tier = self.lin.tier(node)
        if det == "feed_silence":
            return "SEV1"
        if det in SEV1_IF_HIGH:
            return "SEV1" if tier == "H" else "SEV2"
        if det in ("feed_volume", "plausibility", "lag"):
            return "SEV2"
        if det == "volume":
            return "SEV2" if direction == "down" else "SEV3"
        if det == "ratio" or (det in ("tail", "cusum") and direction == "up"):
            return "SEV1" if tier == "H" and x >= 5 * lam else "SEV2"
        if det in ("tail", "cusum", "silence"):
            return {"H": "SEV1", "M": "SEV2", "L": "SEV3"}[tier]
        return "SEV3"  # novel_code, distribution

    # 15-min contract detectors (60-min sliding windows, §7). An empty window keeps the previous state.
    def _contracts(self, k: int, t: int) -> None:
        b, B = self.b, self.base
        rw = b.window(b.rule, k)
        for r, i in b.rules.items():
            node = f"rule:{r}"
            n, bad = int(rw[i, 0]), int(rw[i, 2] + rw[i, 3])
            if n:
                s = binom_s(bad, n, B.p_exec[i])
                thr = self._stat("exec_errors", node, s)
                self.fire(("exec_errors", node), s >= thr and (bad >= 5 or self._on("exec_errors", node)), "exec_errors", node, t, s, thr, "up",
                          bad, n * B.p_exec[i])  # fmt: skip
            errors_now = int(b.rule[i, 2, k % RING])
            self.fire(("exec_errors_any", node), errors_now > 0 and self.lin.crit[r] == "high", "exec_errors",
                      node, t, errors_now, 1, "up", errors_now, 0, immediate=True)  # fmt: skip

        fw = b.window(b.feed, k)
        for f, i in b.feeds.items():
            node = f"feed:{f}"
            n, u = int(fw[i, 1]), int(fw[i, 2])
            if n:
                s = binom_s(u, n, B.p_unmapped[i])
                thr = self._stat("unmapped", node, s)
                self.fire(("unmapped", node), s >= thr and (u >= 10 or self._on("unmapped", node)), "unmapped", node, t, s, thr, "up", u,
                          n * B.p_unmapped[i])  # fmt: skip
            novel = sum((h[i] for h in b.novel_hist), Counter())
            for key in [
                x for x in self.active if x[0] == "novel_code" and x[1] == node
            ]:
                if novel[key[2]] == 0:
                    self.clear(key)
            for code, cnt in novel.items():
                self.fire(("novel_code", node, code), cnt >= 10 or self._on("novel_code", node, code), "novel_code", node, t, cnt, 10, "up", cnt, 0,
                          code=code)  # fmt: skip
            p95, limit = b.lag_p95[i, k % RING], max(B.lag_p99[i] + 30, 60)
            if not np.isnan(p95):  # no arrivals: keep the run
                self.lag_run[i] = self.lag_run[i] + 1 if p95 > limit else 0
                self.fire(
                    ("lag", node),
                    self.lag_run[i] >= 2,
                    "lag",
                    node,
                    t,
                    p95,
                    limit,
                    "up",
                    p95,
                    B.lag_p99[i],
                )
            if (last := b.last_ingest[i]) is not None:
                lam = expected_events(B.feed[i], last, k)
                s = lam / LN10
                thr = self._stat("feed_silence", node, s)
                self.fire(("feed_silence", node), t - last >= 30 and s >= thr, "feed_silence", node, t, s, thr,
                          "down", 0, lam, gap_minutes=t - last)  # fmt: skip

        cw = b.window(b.concept, k)
        for c, i in b.concepts.items():
            node = f"concept:{c}"
            vol, nulls, unit_bad, implausible = (int(v) for v in cw[i])
            if vol:
                s = binom_s(nulls, vol, B.p_null[i])
                thr = self._stat("null", node, s)
                self.fire(("null", node), s >= thr and (nulls >= 10 or self._on("null", node)), "null", node, t, s, thr, "up", nulls,
                          vol * B.p_null[i])  # fmt: skip
                self.fire(
                    ("unit", node),
                    unit_bad >= 5 or (unit_bad > 0 and self._on("unit", node)),
                    "unit",
                    node,
                    t,
                    unit_bad,
                    5,
                    "up",
                    unit_bad,
                    0,
                )
                self.fire(("plausibility", node), implausible > 0.05 * vol and (implausible >= 5 or self._on("plausibility", node)), "plausibility",
                          node, t, implausible / vol, 0.05, "up", implausible, 0)  # fmt: skip
            if c in B.psi and len(b.values[c]) >= 50:
                d = psi(*B.psi[c], [v for _, v in b.values[c]])
                thr = self._stat("distribution", node, d)
                self.fire(
                    ("distribution", node), d > thr, "distribution", node, t, d, thr
                )

    # 60-min output and volume detectors
    def _hourly(self, k: int, t: int) -> None:
        b, B = self.b, self.base
        how = ((k + 1) // 4 - 1) % 168
        rw = b.window(b.rule, k)
        for r, i in b.rules.items():
            node, st = f"rule:{r}", self.out[r]
            x, lam = int(rw[i, 1]), float(B.fired[i, how])
            self._counts("", node, st.counts, x, lam, t)
            s = st.silence.update(x, lam)
            thr = self._stat("silence", node, s)
            self.fire(
                ("silence", node),
                s >= thr,
                "silence",
                node,
                t,
                s,
                thr,
                "down",
                0,
                st.silence.Lambda,
            )
            eligible = int(rw[i, 0] - rw[i, 2] - rw[i, 3])
            for name, cusum, direction in (
                ("ratio_up", st.ratio_up, "up"),
                ("ratio_down", st.ratio_down, "down"),
            ):
                h = self._thr(name, node)
                cusum.update(x, eligible, h)
                self._stat(name, node, cusum.S)
                self.fire((name, node), not cusum.armed, "ratio", node, t, cusum.S, h, direction, x,
                          eligible * B.p_ratio[i])  # fmt: skip
            if (
                node in self.volume
            ):  # event-triggered rule (AMIOTSH): volume = trigger events (§7)
                self._counts(
                    "volume.",
                    node,
                    self.volume[node],
                    int(rw[i, 0]),
                    float(B.evals[i, how]),
                    t,
                )
        cw = b.window(b.concept, k)
        for c, i in b.concepts.items():
            if (node := f"concept:{c}") in self.volume:
                self._counts(
                    "volume.",
                    node,
                    self.volume[node],
                    int(cw[i, 0]),
                    float(B.volume[i, how]),
                    t,
                )
        for f in b.feeds:  # §7 feed_volume: ≥ 3 concepts of one feed down within 6 h
            down = sorted(
                c
                for c, slot in self.vol_down.items()
                if self.lin.feed_of[c] == f and slot > k - 24
            )
            self.fire(("feed_volume", f), len(down) >= 3, "feed_volume", f"feed:{f}", t, len(down), 3, "down",
                      len(down), 0, concepts=down)  # fmt: skip

    def _counts(
        self, prefix: str, node: str, st: Counts, x: int, lam: float, t: int
    ) -> None:
        det = "volume" if prefix else None
        up, down = tail(x, lam)
        thr = self._stat(prefix + "tail_up", node, up)
        self.fire((prefix + "tail_up", node), up >= thr and x >= 5 and x >= 3 * lam, det or "tail", node, t, up,
                  thr, "up", x, lam, test="tail")  # fmt: skip
        if lam >= 5:
            thr = self._stat(prefix + "tail_down", node, down)
            self.fire((prefix + "tail_down", node), down >= thr, det or "tail", node, t, down, thr, "down", x, lam,
                      test="tail")  # fmt: skip
        for name, cusum, direction in (
            ("cusum_up", st.up, "up"),
            ("cusum_down", st.down, "down"),
        ):
            h = self._thr(prefix + name, node)
            cusum.update(x, lam, h)
            self._stat(prefix + name, node, cusum.S)
            self.fire((prefix + name, node), not cusum.armed, det or "cusum", node, t, cusum.S, h, direction, x,
                      lam, test="cusum")  # fmt: skip
