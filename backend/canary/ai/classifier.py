import logging
from pathlib import Path

import joblib
import sklearn

from canary.ai import rules_baseline
from canary.ai.features import NAMES

log = logging.getLogger(__name__)
MODEL = Path(__file__).with_name("model.joblib")  # written by `make train`
_cache: dict = {}


def load(path: Path | None = None) -> dict | None:
    """The trained model, or None if it is missing or was built for other features or another scikit-learn."""
    path = path or MODEL
    if not path.exists():
        return None
    mtime = path.stat().st_mtime
    if _cache.get("key") != (path, mtime):
        m = joblib.load(path)
        ok = (
            m["features"] == list(NAMES)
            and m["sklearn"].split(".")[:2] == sklearn.__version__.split(".")[:2]
        )
        if not ok:
            log.warning(
                "ignoring %s: stale features or scikit-learn version; using the decision table",
                path,
            )
        _cache.update(key=(path, mtime), model=m if ok else None)
    return _cache["model"]


def triage(f: dict[str, float]) -> dict:
    m = load()
    if (
        m is None or f["notice"]
    ):  # notices are population shifts by policy (§7), and the model never saw one
        return rules_baseline.triage(f)
    p = m["model"].predict_proba([[f[n] for n in NAMES]])[0]
    probs = {str(c): round(float(x), 3) for c, x in zip(m["model"].classes_, p)}
    return {
        "method": "model",
        "probabilities": probs,
        "top_cause": max(probs, key=probs.get),
        "top_features": [n for n in m["importance"] if f[n] != 0][
            :5
        ],  # global importance, non-zero here
        "model_version": m["version"],
    }
