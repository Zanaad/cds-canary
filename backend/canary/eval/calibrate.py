import json
from concurrent.futures import ProcessPoolExecutor

from canary.detect.manager import CALIBRATION, calibrated
from canary.engine import Engine
from canary.sim.hospital import DAY

SEEDS, DAYS, WARMUP = (
    range(1, 21),
    14,
    28,
)  # 14 healthy days each; 20 seeds, not §7’s 10 (TECHNICAL_DESIGN.md §7)


def observe(seed: int) -> dict[str, float]:
    eng = Engine(seed, WARMUP, calibrating=True)
    for _ in eng.run((WARMUP + DAYS) * DAY):
        pass
    return eng.detectors.max_stats


def main() -> None:
    with ProcessPoolExecutor() as pool:
        runs = list(pool.map(observe, SEEDS))
    thresholds = calibrated(runs)
    out = {
        "seeds": [SEEDS.start, SEEDS.stop - 1],
        "days": DAYS,
        "thresholds": thresholds,
    }
    CALIBRATION.write_text(json.dumps(out, indent=1, sort_keys=True) + "\n")
    print(f"wrote {CALIBRATION} ({len(thresholds)} detector × scope thresholds)")


if __name__ == "__main__":
    main()
