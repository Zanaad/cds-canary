"""`python -m canary.eval.report`: render the last evaluation run into results.json, docs/EVALUATION.md and the README."""

import json
import math
import os
import platform
import re
import statistics
from collections import Counter
from datetime import date
from pathlib import Path

import numpy as np
import sklearn
from sklearn.metrics import f1_score

from canary.settings import settings

RESULTS = Path(__file__).with_name("results.json")  # served by GET /api/eval/latest
ROOT = Path(__file__).parents[3]
RAW = Path(settings.db_path).parent / "eval-raw.json"
FAULTS = ["CODE_REMAP", "MISSING_FIELD", "UNIT_MISMATCH", "THRESHOLD_MUTATION", "FEED_INTERRUPTION", "LATENCY",
          "TERMINOLOGY_DRIFT", "PARTIAL_INGESTION"]  # fmt: skip


def wilson(k: int, n: int, z: float = 1.96) -> str:
    if n == 0:
        return "—"
    p, d = k / n, 1 + z * z / n
    c, h = (
        (p + z * z / (2 * n)) / d,
        z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d,
    )
    return f"{p:.0%} ({max(0, c - h):.0%}–{min(1, c + h):.0%})"


def minutes(x: float | None) -> str:
    return "—" if x is None else f"{x:.0f} min" if x < 120 else f"{x / 60:.1f} h"


def rate_ttd(xs: list[int | None]) -> str:
    hit = [x for x in xs if x is not None]
    return f"{len(hit)}/{len(xs)} · {minutes(statistics.median(hit)) if hit else '—'}"


def per100(k: int, rule_days: float) -> str:
    return f"{100 * k / rule_days:.2f}" if rule_days else "—"


def build(raw: dict) -> dict:
    healthy = [s["healthy"] for s in raw["results"]]
    runs = [r for s in raw["results"] for r in s["runs"]]
    faults = [r for r in runs if r["type"] in FAULTS]
    surge = [r for r in runs if r["type"] == "CENSUS_SURGE"]
    by = {f: [r for r in faults if r["type"] == f] for f in FAULTS}
    hours = raw["fault_hours"]
    tables = []

    rows = []
    for f, rs in by.items():
        d = [r["detect_min"] for r in rs if r["detect_min"] is not None]
        rows.append([f, len(rs), wilson(len(d), len(rs)), minutes(statistics.median(d)) if d else "—",
                     minutes(float(np.percentile(d, 90))) if d else "—", sum(r["missed"] for r in rs),
                     sum(r["spurious"] for r in rs)])  # fmt: skip
    tables.append({"title": f"Detection within {hours} h, by fault type", "readme": True,
                   "note": "Detected = a malfunction incident on the fault's lineage. Time to detect = incident open − "
                           "fault start. Missed/spurious alerts: firings in the clean twin run but not the fault run "
                           "(and the reverse) between onset and detection, summed over runs.",
                   "columns": ["Fault", "Runs", "Detection rate (95% CI)", "Median time to detect", "p90",
                               "Missed alerts", "Spurious alerts"], "rows": rows})  # fmt: skip

    tables.append({"title": "Comparators: detected / runs · median time to detect", "readme": True,
                   "note": "SPC: c-chart on daily firing counts per rule with the 4 Western Electric tests, centred on "
                           "the learned baseline. Naive: a rule has not fired for 24 h. Comparator alarms count only on "
                           "rules downstream of the broken node.",
                   "columns": ["Fault", "CDS Canary", "SPC c-chart", "No firing in 24 h"],
                   "rows": [[f, rate_ttd([r["detect_min"] for r in rs]), rate_ttd([r["spc_min"] for r in rs]),
                             rate_ttd([r["naive_min"] for r in rs])] for f, rs in by.items()]})  # fmt: skip

    periods = ["peak 04-08", "day 08-22", "night 22-04"]
    rows = []
    for p in periods:
        rs = [r for r in faults if r["period"] == p]
        d = [r["detect_min"] for r in rs if r["detect_min"] is not None]
        rows.append(
            [
                p,
                len(rs),
                wilson(len(d), len(rs)),
                minutes(statistics.median(d)) if d else "—",
            ]
        )
    tables.append({"title": "Detection by onset period (all faults)", "columns": ["Onset", "Runs", "Detection rate (95% CI)",
                   "Median time to detect"], "rows": rows})  # fmt: skip

    rule_days = 6 * sum(h["days"] for h in healthy)
    surge_days = 6 * len(surge) * hours // 24
    tables.append({"title": "False alarms", "readme": True,
                   "note": "Healthy: no fault. Surge: census ×1.2–1.6, nothing broken (the negative control).",
                   "columns": ["Scenario", "Runs", "Rule-days", "Malfunction incidents", "Per 100 rule-days",
                               "Population-shift notices", "SPC alarms / 100 rule-days", "Naive alarms / 100 rule-days"],
                   "rows": [["healthy", len(healthy), rule_days, sum(h["malfunction"] for h in healthy),
                             per100(sum(h["malfunction"] for h in healthy), rule_days), sum(h["notices"] for h in healthy),
                             per100(sum(h["spc"] for h in healthy), rule_days), per100(sum(h["naive"] for h in healthy), rule_days)],
                            ["surge", len(surge), surge_days, sum(r["malfunction"] for r in surge),
                             per100(sum(r["malfunction"] for r in surge), surge_days), sum(r["notices"] for r in surge),
                             "—", "—"]]})  # fmt: skip

    tri = [r for r in faults if "triage_model" in r]
    truth = [r["type"] for r in tri]
    rows = []
    for name, key in (
        ("classifier", "triage_model"),
        ("decision table", "triage_table"),
    ):
        pred = [r[key] for r in tri]
        acc = sum(a == b for a, b in zip(truth, pred)) / len(tri) if tri else 0
        f1 = (
            f1_score(
                truth, pred, labels=sorted(set(truth)), average="macro", zero_division=0
            )
            if tri
            else 0
        )
        rows.append([name, len(tri), f"{acc:.3f}", f"{f1:.3f}"])
    tables.append({"title": "Triage on detected incidents", "readme": True,
                   "note": f"Model {raw['model']}, trained on seeds 1–40; features frozen at incident open + 60 sim-min.",
                   "columns": ["Method", "Incidents", "Accuracy", "Macro-F1"], "rows": rows})  # fmt: skip
    cols = sorted({r["triage_model"] for r in tri} | set(truth))
    cm = Counter((r["type"], r["triage_model"]) for r in tri)
    tables.append({"title": "Classifier confusion matrix (rows: injected, columns: predicted)",
                   "columns": ["Injected", *cols], "rows": [[t, *(cm[t, c] for c in cols)] for t in FAULTS]})  # fmt: skip

    t = raw["throughput"]
    tables.append({"title": "Throughput (headless engine, one process, nothing else running)",
                   "columns": ["Seed", "Live days", "Events", "Seconds", "Events/s"],
                   "rows": [[t["seed"], t["days"], f"{t['events']:,}", f"{t['seconds']:.1f}",
                             f"{t['events'] / t['seconds']:,.0f}"]]})  # fmt: skip
    meta = {"date": date.today().isoformat(), "seeds": raw["seeds"], "healthy_days": raw["healthy_days"],
            "fault_hours": hours, "model": raw["model"], "python": platform.python_version(),
            "sklearn": sklearn.__version__, "platform": f"{platform.system()} {platform.machine()}",
            "cpus": os.cpu_count()}  # fmt: skip
    return {"meta": meta, "tables": tables}


def table_md(t: dict) -> str:
    lines = [
        f"### {t['title']}",
        "",
        "| " + " | ".join(t["columns"]) + " |",
        "|---" * len(t["columns"]) + "|",
    ]
    lines += ["| " + " | ".join(str(x) for x in row) + " |" for row in t["rows"]]
    return "\n".join(lines + (["", t["note"]] if t.get("note") else []))


def markdown(res: dict) -> str:
    m = res["meta"]
    return "\n\n".join([
        "# Evaluation",
        "Generated by `make eval` (`python -m canary.eval.runner`); do not edit by hand.",
        (f"- Date: {m['date']} · {m['platform']}, {m['cpus']} CPUs · Python {m['python']} · scikit-learn {m['sklearn']}\n"
        f"- Seeds {m['seeds']} (never used for tuning, calibration or training)\n"
        f"- Per seed: one healthy run of {m['healthy_days']} live days (also the clean twin), and one run per fault "
        f"type plus a census surge, each injected on live day 2 at a random 15-min boundary with §9 ranges and "
        f"watched for {m['fault_hours']} h\n- Triage model: {m['model']}"),
        "## Results",
        *(table_md(t) for t in res["tables"]),
        ("## Limitations\n\n"
        "- Synthetic data: the hospital, codes, rules and volumes are simulated; no real alert logs were used.\n"
        "- Self-made faults: the detectors and the faults were designed by the same people, so these rates are an "
        "upper bound for faults of these kinds and say nothing about other failure modes.\n"
        "- The classifier learns this simulator's fault signatures; real-world accuracy is unknown.\n"
        "- Comparators are simple baselines (no tuning on these seeds), not production monitoring products."),
    ]) + "\n"  # fmt: skip


def write(res: dict) -> None:
    RESULTS.write_text(json.dumps(res, indent=1) + "\n")
    (ROOT / "docs" / "EVALUATION.md").write_text(markdown(res))
    readme = ROOT / "README.md"
    body = "\n\n".join(table_md(t) for t in res["tables"] if t.get("readme"))
    block = f"<!-- eval:start -->\n_From `docs/EVALUATION.md` ({res['meta']['date']}, `make eval`):_\n\n{body}\n<!-- eval:end -->"
    text = readme.read_text()
    readme.write_text(
        re.sub(
            r"<!-- eval:start -->.*<!-- eval:end -->",
            lambda _: block,
            text,
            flags=re.DOTALL,
        )
    )


if __name__ == "__main__":
    write(build(json.loads(RAW.read_text())))
