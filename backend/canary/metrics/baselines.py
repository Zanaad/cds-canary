from dataclasses import dataclass

import numpy as np

from canary.metrics.buckets import RING, Buckets

FLOOR = 0.02  # §7 λ0 floor
PSI_EPS = 1e-4


@dataclass
class Baselines:
    fired: np.ndarray  # (rules, 168) expected firings per hour-of-week
    evals: np.ndarray  # (rules, 168)
    volume: np.ndarray  # (concepts, 168)
    feed: (
        np.ndarray
    )  # (feeds, 672) messages per 15-min slot-of-week: arrivals cluster within hours
    live: np.ndarray  # concepts with live volume (TSH is historical-only)
    p_ratio: np.ndarray  # firing ratio per rule
    p_exec: np.ndarray  # (errors + skips) / evals per rule
    p_unmapped: np.ndarray  # per feed
    p_null: np.ndarray  # per concept
    lag_p99: np.ndarray  # per feed
    psi: dict[
        str, tuple[np.ndarray, np.ndarray]
    ]  # concept -> (bin edges, reference shares)


def _mean_by(
    index: np.ndarray, size: int, counts: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    occ = np.bincount(index, minlength=size)
    sums = np.stack([np.bincount(index, weights=row, minlength=size) for row in counts])
    return np.divide(sums, occ, out=np.zeros_like(sums), where=occ > 0), occ


def seasonal(counts: np.ndarray, per_day: int = 24) -> np.ndarray:
    """§7 λ0 per period-of-week: its mean shrunk toward period-of-day × weekday profile (weight 4)."""
    n, H = counts.shape
    week, h = 7 * per_day, np.arange(H)
    mean_how, n_h = _mean_by(h % week, week, counts)
    mean_hod, _ = _mean_by(h % per_day, per_day, counts)
    days = H // per_day
    daily = counts[:, : days * per_day].reshape(n, days, per_day).sum(-1)
    wd_mean, wd_occ = _mean_by(np.arange(days) % 7, 7, daily)
    overall = daily.mean(1, keepdims=True) if days else np.zeros((n, 1))
    wf = np.ones((n, 7))
    np.divide(wd_mean, overall, out=wf, where=(wd_occ > 0) & (overall > 0))
    w = np.arange(week)
    lam = (n_h * mean_how + 4 * mean_hod[:, w % per_day] * wf[:, w // per_day]) / (
        n_h + 4
    )
    return np.maximum(lam, FLOOR)


def learn(b: Buckets, n_slots: int) -> Baselines:
    assert n_slots <= RING and n_slots % 4 == 0
    hours = n_slots // 4

    def hourly(arr):  # (..., RING) slots → (..., hours)
        return arr[..., :n_slots].reshape(*arr.shape[:-1], hours, 4).sum(-1)

    rule, concept, feed = hourly(b.rule), hourly(b.concept), hourly(b.feed)
    totals = lambda a: a.sum(-1).astype(float)
    beta = lambda k, n: (k + 1) / (n + 2)  # §7 Beta(1,1) smoothing
    eligible = totals(rule[:, 0]) - totals(rule[:, 2]) - totals(rule[:, 3])
    return Baselines(
        fired=seasonal(rule[:, 1]),
        evals=seasonal(rule[:, 0]),
        volume=seasonal(concept[:, 0]),
        feed=seasonal(b.feed[:, 3, :n_slots], per_day=96),
        live=totals(concept[:, 0]) > 0,
        p_ratio=beta(totals(rule[:, 1]), eligible),
        p_exec=beta(totals(rule[:, 2]) + totals(rule[:, 3]), totals(rule[:, 0])),
        p_unmapped=beta(totals(feed[:, 2]), totals(feed[:, 1])),
        p_null=beta(totals(concept[:, 1]), totals(concept[:, 0])),
        lag_p99=np.array(
            [np.percentile(lags, 99) if lags else 0.0 for lags in b.warm_lags]
        ),
        psi={c: psi_reference(v) for c, v in b.warm_values.items() if len(v) >= 50},
    )


def psi_reference(
    values: list[float],
) -> tuple[np.ndarray, np.ndarray]:  # 20 quantile bins of warm-up
    edges = np.unique(np.quantile(values, np.linspace(0, 1, 21)[1:-1]))
    return edges, _shares(edges, values)


def _shares(edges: np.ndarray, values: list[float]) -> np.ndarray:
    counts = np.bincount(
        np.searchsorted(edges, values, side="right"), minlength=len(edges) + 1
    )
    return np.maximum(counts / len(values), PSI_EPS)


def psi(edges: np.ndarray, ref: np.ndarray, values: list[float]) -> float:
    cur = _shares(edges, values)
    return float(np.sum((cur - ref) * np.log(cur / ref)))
