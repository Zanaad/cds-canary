import argparse
from collections import Counter
from time import perf_counter

from canary.engine import Engine
from canary.sim.generator import golden_hash, load_params
from canary.sim.hospital import DAY


def summarize(seed: int, days: int) -> dict:
    t0, eng = perf_counter(), Engine(seed)
    events, outcomes = Counter(), Counter()
    for ev, evals in eng.run(days * DAY):
        events[
            "historical" if ev.attrs.get("historical") else f"{ev.feed}/{ev.kind}"
        ] += 1
        for e in evals:
            outcomes[(e.rule_id, e.outcome)] += 1
    return {
        "seconds": perf_counter() - t0,
        "days": days,
        "events": events,
        "outcomes": outcomes,
        "signals": Counter(
            (x.detector, x.severity_hint) for x in eng.detectors.signals
        ),
    }


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Run the simulated hospital headless and report rates."
    )
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--days", type=int, default=28)
    ap.add_argument(
        "--golden",
        action="store_true",
        help="print the §4 golden hash (first 2 sim-days) and exit",
    )
    a = ap.parse_args()
    if a.golden:
        print(golden_hash(a.seed))
        return
    s = summarize(a.seed, a.days)
    total = sum(s["events"].values())
    print(
        f"seed {a.seed} · {a.days} days · {total:,} events in {s['seconds']:.1f} s ({total / s['seconds']:,.0f}/s)"
    )
    for k, n in sorted(s["events"].items()):
        print(f"  {k:<22} {n / a.days:8.1f}/day")
    print(f"  {'rule':<12} {'fired/day':>9}  target     not_met  suppr  skipped  error")
    for rule, (lo, hi) in load_params()["rule_targets_per_day"].items():
        o = {k[1]: v for k, v in s["outcomes"].items() if k[0] == rule}
        rate = o.get("fired", 0) / a.days
        ok = "ok" if lo <= rate <= hi else "OUT"
        print(
            f"  {rule:<12} {rate:9.1f}  {lo:g}–{hi:g} {ok:<3} {o.get('not_met', 0):7} {o.get('suppressed', 0):6}"
            f" {o.get('skipped_missing_input', 0):8} {o.get('error', 0):6}"
        )
    print("  signals:", dict(sorted(s["signals"].items())) or "none")


if __name__ == "__main__":
    main()
