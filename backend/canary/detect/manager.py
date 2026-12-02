import json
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
DEFAULTS = {  # §7 defaults; CUSUM h raised from 5 to meet the §14 ARL and surge targets (docs/DECISIONS.md)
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


def load_thresholds() -> dict[str, float]:
    return (
        json.loads(CALIBRATION.read_text())["thresholds"]
        if CALIBRATION.exists()
        else {}
    )


GUMBEL_Q = 1e-4  # chance that one healthy 14-day run exceeds a threshold


def calibrated(runs: list[dict[str, float]]) -> dict[str, float]:
    """Per detector × scope: max(default, §7 rule, Gumbel quantile of the per-run maxima) (docs/DECISIONS.md)."""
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
class Counts:  # tail + CUSUM state for one count series
    up: Cusum = field(default_factory=lambda: Cusum(2.0))
    down: Cusum = field(default_factory=lambda: Cusum(0.4))


@dataclass
class Output:
    counts: Counts
    silence: Silence
    ratio_up: BinomialCusum
    ratio_down: BinomialCusum


class Detectors:
    def __init__(
        self,
        b: Buckets,
        lineage: Lineage,
        rules: list[Rule],
        warm_slots: int,
        thresholds=None,
    ):
        self.b, self.lin, self.rules, self.warm_slots = b, lineage, rules, warm_slots
        self.thresholds = load_thresholds() if thresholds is None else thresholds
        self.base: Baselines | None = None
        self.signals: list[Signal] = []
        self.active: set[tuple] = set()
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

    # helpers
    def _thr(self, name: str, node: str) -> float:
        return self.thresholds.get(
            f"{name}|{node}", DEFAULTS[name.removeprefix("volume.")]
        )

    def _stat(self, name: str, node: str, value: float) -> float:
        key = f"{name}|{node}"
        self.max_stats[key] = max(self.max_stats.get(key, 0.0), float(value))
        return self._thr(name, node)

    def _edge(
        self, key: tuple, cond: bool
    ) -> bool:  # raise once per episode; re-arm when the condition clears
        was = key in self.active
        if cond:
            self.active.add(key)
        else:
            self.active.discard(key)
        return cond and not was

    def _severity(
        self, det: str, node: str, direction: str, x: float = 0, lam: float = 0
    ) -> str:  # §7 table
        tier = self.lin.tier(node)
        if det == "feed_silence":
            return "SEV1"
        if det in ("exec_errors", "unit", "unmapped", "null"):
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

    def _signal(
        self,
        det,
        node,
        t,
        stat,
        thr,
        direction="none",
        observed=None,
        expected=None,
        **details,
    ):
        scope_type, scope_id = node.split(":", 1)
        sev = self._severity(det, node, direction, observed or 0, expected or 0)
        self.signals.append(
            Signal(
                signal_id=f"S{len(self.signals) + 1:06d}",
                detector=det,
                scope_type=scope_type,
                scope_id=scope_id,
                sim_min=t,
                statistic=round(float(stat), 4),
                threshold=float(thr),
                direction=direction,
                observed=None if observed is None else float(observed),
                expected=None if expected is None else round(float(expected), 4),
                details=details,
                severity_hint=sev,
            )
        )

    # 15-min contract detectors (60-min sliding windows, §7)
    def _contracts(self, k: int, t: int) -> None:
        b, B = self.b, self.base
        rw = b.window(b.rule, k)
        for r, i in b.rules.items():
            node = f"rule:{r}"
            n, bad = int(rw[i, 0]), int(rw[i, 2] + rw[i, 3])
            if n:
                s = binom_s(bad, n, B.p_exec[i])
                thr = self._stat("exec_errors", node, s)
                if self._edge(("exec_errors", node), s >= thr and bad >= 5):
                    self._signal(
                        "exec_errors", node, t, s, thr, "up", bad, n * B.p_exec[i]
                    )
            errors_now = int(b.rule[i, 2, k % RING])
            if self._edge(
                ("exec_errors_any", node), errors_now > 0 and self.lin.crit[r] == "high"
            ):
                self._signal(
                    "exec_errors",
                    node,
                    t,
                    errors_now,
                    1,
                    "up",
                    errors_now,
                    0,
                    immediate=True,
                )

        fw = b.window(b.feed, k)
        novel = [
            sum((h[i] for h in b.novel_hist), Counter()) for i in range(len(b.feeds))
        ]
        for f, i in b.feeds.items():
            node = f"feed:{f}"
            n, u = int(fw[i, 1]), int(fw[i, 2])
            if n:
                s = binom_s(u, n, B.p_unmapped[i])
                thr = self._stat("unmapped", node, s)
                if self._edge(("unmapped", node), s >= thr and u >= 10):
                    self._signal(
                        "unmapped", node, t, s, thr, "up", u, n * B.p_unmapped[i]
                    )
            for code, cnt in novel[i].items():
                if cnt >= 10 and self._edge(("novel_code", node, code), True):
                    self._signal(
                        "novel_code", node, t, cnt, 10, "up", cnt, 0, code=code
                    )
            p95, limit = b.lag_p95[i, k % RING], max(B.lag_p99[i] + 30, 60)
            self.lag_run[i] = (
                self.lag_run[i] + 1 if p95 > limit else 0
            )  # NaN (no events) breaks the run
            if self._edge(("lag", node), self.lag_run[i] >= 2):
                self._signal("lag", node, t, p95, limit, "up", p95, B.lag_p99[i])
            if (last := b.last_ingest[i]) is not None:
                lam = expected_events(B.feed[i], last, k)
                s = lam / LN10
                thr = self._stat("feed_silence", node, s)
                if self._edge(("feed_silence", node), t - last >= 30 and s >= thr):
                    self._signal(
                        "feed_silence",
                        node,
                        t,
                        s,
                        thr,
                        "down",
                        0,
                        lam,
                        gap_minutes=t - last,
                    )

        cw = b.window(b.concept, k)
        for c, i in b.concepts.items():
            node = f"concept:{c}"
            vol, nulls, unit_bad, implausible = (int(v) for v in cw[i])
            if vol:
                s = binom_s(nulls, vol, B.p_null[i])
                thr = self._stat("null", node, s)
                if self._edge(("null", node), s >= thr and nulls >= 10):
                    self._signal(
                        "null", node, t, s, thr, "up", nulls, vol * B.p_null[i]
                    )
            if self._edge(("unit", node), unit_bad >= 5):
                self._signal("unit", node, t, unit_bad, 5, "up", unit_bad, 0)
            if self._edge(
                ("plausibility", node), implausible >= 5 and implausible > 0.05 * vol
            ):
                self._signal(
                    "plausibility",
                    node,
                    t,
                    implausible / vol,
                    0.05,
                    "up",
                    implausible,
                    0,
                )
            if c in B.psi and len(b.values[c]) >= 50:
                d = psi(*B.psi[c], [v for _, v in b.values[c]])
                thr = self._stat("distribution", node, d)
                if self._edge(("distribution", node), d > thr):
                    self._signal("distribution", node, t, d, thr, "none", None, None)

    # 60-min output and volume detectors
    def _hourly(self, k: int, t: int) -> None:
        b, B = self.b, self.base
        how = ((k + 1) // 4 - 1) % 168
        rw = b.window(b.rule, k)
        for r, i in b.rules.items():
            node, st = f"rule:{r}", self.out[r]
            x, lam = int(rw[i, 1]), float(B.fired[i, how])
            self._counts("", node, st.counts, x, lam, t, k)
            s = st.silence.update(x, lam)
            thr = self._stat("silence", node, s)
            if self._edge(("silence", node), s >= thr):
                self._signal("silence", node, t, s, thr, "down", 0, st.silence.Lambda)
            eligible = int(rw[i, 0] - rw[i, 2] - rw[i, 3])
            for name, cusum, direction in (
                ("ratio_up", st.ratio_up, "up"),
                ("ratio_down", st.ratio_down, "down"),
            ):
                h = self._thr(name, node)
                if cusum.update(x, eligible, h):
                    self._signal(
                        "ratio",
                        node,
                        t,
                        cusum.S,
                        h,
                        direction,
                        x,
                        eligible * B.p_ratio[i],
                    )
                self._stat(name, node, cusum.S)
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
                    k,
                )
        cw = b.window(b.concept, k)
        for c, i in b.concepts.items():
            if f"concept:{c}" in self.volume:
                node = f"concept:{c}"
                self._counts(
                    "volume.",
                    node,
                    self.volume[node],
                    int(cw[i, 0]),
                    float(B.volume[i, how]),
                    t,
                    k,
                )
        for f in b.feeds:  # §7 feed_volume: ≥ 3 concepts of one feed down within 6 h
            down = [
                c
                for c, slot in self.vol_down.items()
                if self.lin.feed_of[c] == f and slot > k - 24
            ]
            if self._edge(("feed_volume", f), len(down) >= 3):
                self._signal(
                    "feed_volume",
                    f"feed:{f}",
                    t,
                    len(down),
                    3,
                    "down",
                    len(down),
                    0,
                    concepts=sorted(down),
                )

    def _counts(
        self, prefix: str, node: str, st: Counts, x: int, lam: float, t: int, k: int
    ) -> None:
        det = "volume" if prefix else None
        up, down = tail(x, lam)
        thr = self._stat(prefix + "tail_up", node, up)
        if self._edge(
            (prefix + "tail_up", node), up >= thr and x >= 5 and x >= 3 * lam
        ):
            self._raise(det or "tail", node, t, up, thr, "up", x, lam, k, test="tail")
        thr = self._stat(prefix + "tail_down", node, down) if lam >= 5 else None
        if self._edge((prefix + "tail_down", node), thr is not None and down >= thr):
            self._raise(
                det or "tail", node, t, down, thr, "down", x, lam, k, test="tail"
            )
        for name, cusum, direction in (
            ("cusum_up", st.up, "up"),
            ("cusum_down", st.down, "down"),
        ):
            h = self._thr(prefix + name, node)
            if cusum.update(x, lam, h):
                self._raise(
                    det or "cusum",
                    node,
                    t,
                    cusum.S,
                    h,
                    direction,
                    x,
                    lam,
                    k,
                    test="cusum",
                )
            self._stat(prefix + name, node, cusum.S)

    def _raise(self, det, node, t, stat, thr, direction, x, lam, k, **details) -> None:
        if det == "volume" and direction == "down" and node.startswith("concept:"):
            self.vol_down[node.split(":", 1)[1]] = k
        self._signal(det, node, t, stat, thr, direction, x, lam, **details)
