"""`python -m canary.ai.train`: §10 triage training on seeds 1–40, one episode per label and seed."""

import argparse
import hashlib
import os
import pickle
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import joblib
import numpy as np
import sklearn
from sklearn.calibration import CalibratedClassifierCV
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.inspection import permutation_importance
from sklearn.metrics import accuracy_score, confusion_matrix, f1_score
from threadpoolctl import threadpool_limits

from canary.ai import rules_baseline
from canary.ai.classifier import MODEL
from canary.ai.features import NAMES, SNAPSHOT
from canary.engine import Engine
from canary.pipeline.faults import sample
from canary.settings import settings
from canary.sim.hospital import DAY
from canary.sim.rng import rng

SRC = Path(__file__).parents[1]
FAULT = {label: label for label in rules_baseline.LABELS} | {
    "POPULATION_SHIFT": "CENSUS_SURGE"
}
HELD_OUT = range(
    33, 41
)  # metrics printed on these seeds; the final model is fit on all
MAX_EPISODE = 2 * DAY


def source_hash() -> str:
    """Snapshots go stale when anything that shapes warm-up state changes."""
    h = hashlib.sha256()
    for p in sorted(SRC.rglob("*")):
        if p.suffix in (".py", ".yaml", ".json") and not {"ai", "api", "eval"} & set(
            p.relative_to(SRC).parts
        ):
            h.update(p.read_bytes())
    return h.hexdigest()[:10]


def snapshot(seed: int) -> bytes:
    """§10: each seed's warm-up runs once; every episode starts from a copy (pickle.loads)."""
    path = (
        Path(settings.db_path).parent
        / "snapshots"
        / f"seed-{seed}-{settings.warmup_days}d-{source_hash()}.pkl"
    )
    if not path.exists():
        eng = Engine(seed, settings.warmup_days)
        for _ in eng.run(settings.warmup_days * DAY):
            pass
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(pickle.dumps(eng, protocol=5))
        tmp.replace(path)
    return path.read_bytes()


def episode(snap: bytes, seed: int, i: int, label: str) -> dict | None:
    """Inject one fault on live day 1; return the features of its first incident at open + 60, if any."""
    r = rng(seed, "train", i)
    eng: Engine = pickle.loads(snap)
    onset = eng.now + 15 * int(r.integers(1, 97))
    for _ in eng.run(onset - 15):
        pass
    eng.inject(FAULT[label], sample(FAULT[label], r), source="scenario", start=onset)
    kind = "population_shift_notice" if label == "POPULATION_SHIFT" else "malfunction"
    t = onset
    while t < onset + MAX_EPISODE:
        t += 15
        for _ in eng.run(t):
            pass
        inc = next(
            (
                x
                for x in eng.incidents.incidents.values()
                if x.opened_sim_min >= onset and x.kind == kind
            ),
            None,
        )
        while inc and inc.merged_into:
            inc = eng.incidents.incidents[inc.merged_into]
        if inc and inc.incident_id in eng.triage_features:
            return {"seed": seed, "label": label, "features": eng.triage_features[inc.incident_id],
                    "detect_min": inc.opened_sim_min - onset}  # fmt: skip
    return None


def run_seed(seed: int) -> list[dict]:
    snap = snapshot(seed)
    rows = [
        episode(snap, seed, i, label) for i, label in enumerate(rules_baseline.LABELS)
    ]
    return [x for x in rows if x]


def fit(X: np.ndarray, y: np.ndarray) -> CalibratedClassifierCV:
    hgb = HistGradientBoostingClassifier(
        max_iter=200, learning_rate=0.1, random_state=0
    )
    cv = min(3, *Counter(y).values())
    return CalibratedClassifierCV(hgb, method="isotonic", cv=cv).fit(X, y)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", default="1-40")
    ap.add_argument("--jobs", type=int, default=os.cpu_count())
    a = ap.parse_args()
    lo, hi = map(int, a.seeds.split("-"))
    with ProcessPoolExecutor(
        a.jobs, initializer=threadpool_limits, initargs=(1,)
    ) as pool:  # one BLAS thread per worker; N × N threads thrash
        rows = [
            x for seed_rows in pool.map(run_seed, range(lo, hi + 1)) for x in seed_rows
        ]
    X = np.array([[x["features"][n] for n in NAMES] for x in rows])
    y = np.array([x["label"] for x in rows])
    held = np.array([x["seed"] in HELD_OUT for x in rows])
    labels = list(rules_baseline.LABELS)

    model = fit(X[~held], y[~held])
    pred = model.predict(X[held])
    table = np.array(
        [rules_baseline.triage(dict(zip(NAMES, x)))["top_cause"] for x in X[held]]
    )
    scores = {
        name: (
            accuracy_score(y[held], p),
            f1_score(
                y[held],
                p,
                labels=sorted(set(y[held])),
                average="macro",
                zero_division=0,
            ),
        )
        for name, p in (("model", pred), ("decision table", table))
    }
    for name, (acc, f1) in scores.items():
        print(
            f"held-out seeds {HELD_OUT.start}-{HELD_OUT.stop - 1} · {name}: accuracy {acc:.3f}, macro-F1 {f1:.3f}"
        )

    final = fit(X, y)
    imp = permutation_importance(
        final, X, y, n_repeats=5, random_state=0
    ).importances_mean
    order = [NAMES[i] for i in np.argsort(-imp) if imp[i] > 0]
    version = f"triage-{hashlib.sha256(X.tobytes() + y.tobytes()).hexdigest()[:8]}"
    joblib.dump({"model": final, "features": list(NAMES), "importance": order, "version": version,
                 "sklearn": sklearn.__version__}, MODEL)  # fmt: skip
    card(
        MODEL.with_name("model_card.md"),
        version,
        rows,
        y,
        held,
        pred,
        scores,
        order,
        imp,
        labels,
        a.seeds,
    )
    print(f"wrote {MODEL} ({version}, {len(rows)} episodes)")


def card(path, version, rows, y, held, pred, scores, order, imp, labels, seeds) -> None:
    counts = Counter(y)
    cm = confusion_matrix(y[held], pred, labels=labels)
    detect = {
        label: sorted(x["detect_min"] for x in rows if x["label"] == label)
        for label in labels
    }
    lines = [
        "# Triage model card",
        "",
        "Generated by `make train`; do not edit by hand.",
        "",
        f"- Version: `{version}` · scikit-learn {sklearn.__version__}",
        "- Model: HistGradientBoostingClassifier with isotonic calibration (CalibratedClassifierCV).",
        (
            f"- Data: simulated episodes on seeds {seeds}, one per label and seed; the label's fault is injected on"
            f" live day 1 with §9 ranges. Features are taken at incident open + {SNAPSHOT} sim-min."
        ),
        (
            f"- Episodes without a matching incident within {MAX_EPISODE // 60} h are dropped"
            " (e.g. subtle threshold edits that no detector flags)."
        ),
        (
            "- Population-shift notices are triaged by the decision table: the policy already labels them, and"
            " calibrated detectors almost never raise one under a surge, so there are few or no examples."
        ),
        "- Macro-F1 averages the labels present in the held-out set.",
        "- **Limitation:** the classifier learns this simulator's fault signatures; real-world accuracy is unknown.",
        "",
        "| Label | Episodes | Median minutes onset → incident |",
        "|---|---|---|",
        *(
            f"| {x} | {counts[x]} | {detect[x][len(detect[x]) // 2] if detect[x] else '—'} |"
            for x in labels
        ),
        "",
        f"## Held-out seeds {HELD_OUT.start}–{HELD_OUT.stop - 1} (model fit on the other seeds)",
        "",
        "| Method | Accuracy | Macro-F1 |",
        "|---|---|---|",
        *(f"| {name} | {acc:.3f} | {f1:.3f} |" for name, (acc, f1) in scores.items()),
        "",
        "Confusion matrix (rows: true, columns: predicted, same order):",
        "",
        "| | " + " | ".join(x[:6] for x in labels) + " |",
        "|---" * (len(labels) + 1) + "|",
        *(
            f"| {x} | " + " | ".join(str(v) for v in row) + " |"
            for x, row in zip(labels, cm)
        ),
        "",
        "## Permutation importance (final model, all seeds)",
        "",
        *(f"- `{n}` {imp[NAMES.index(n)]:.3f}" for n in order[:15]),
        "",
    ]
    path.write_text("\n".join(lines))


if __name__ == "__main__":
    main()
