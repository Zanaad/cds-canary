import hashlib
import json
import math
from collections import defaultdict
from dataclasses import asdict
from pathlib import Path

import numpy as np
import yaml

from canary.models import RawEvent
from canary.sim.hospital import admit_patient, los_minutes
from canary.sim.rng import rng


def load_params() -> dict:
    P = yaml.safe_load((Path(__file__).parent / "params.yaml").read_text())
    for spec in P["labs"].values():
        spec["cum"] = list(
            zip(np.cumsum(list(spec["codes"].values())).tolist(), spec["codes"])
        )
    for key in ("hour_of_day", "weekday"):
        P[key] = (np.array(P[key]) / np.mean(P[key])).tolist()
    return P


class Generator:
    def __init__(self, seed: int, params: dict | None = None):
        self.seed, self.P = seed, params or load_params()
        self.hour = self.serial = self.seq = 0
        self.surge_serial = (
            10**6
        )  # surge patients get their own serials, so the base hospital is unchanged
        self.surges: dict[
            str, list
        ] = {}  # fault id -> [start, end | None, multiplier] (CENSUS_SURGE)
        self.buckets: dict[int, list] = defaultdict(list)
        r = rng(
            seed, "census"
        )  # steady-state census at the epoch; its pre-epoch events are imported as historical
        for _ in range(r.poisson(self.P["admissions_per_day"] * self.P["los_days"][0])):
            los = los_minutes(self.P, r, length_biased=True)
            self._admit(-int(r.integers(0, los)), los)

    def _admit(self, admit: int, los: int | None = None, surge: bool = False) -> None:
        if surge:
            serial, self.surge_serial = self.surge_serial, self.surge_serial + 1
        else:
            serial, self.serial = self.serial, self.serial + 1
        r = rng(self.seed, "patient", serial)
        events = admit_patient(serial, admit, los or los_minutes(self.P, r), self.P, r)
        for i, e in enumerate(events):
            if e["event_time"] < 0:
                e["attrs"]["historical"] = True
                e["ingest_time"] = max(e["ingest_time"], 0)
            bucket = (
                max(admit, 0) // 60
                if e["attrs"].get("historical")
                else e["event_time"] // 60
            )
            self.buckets[bucket].append((e["event_time"], serial, i, e))

    def batch(self) -> list[RawEvent]:
        h, P = self.hour, self.P
        self.hour += 1
        r = rng(self.seed, "admissions", h)
        rate = (
            P["admissions_per_day"]
            / 24
            * P["hour_of_day"][h % 24]
            * P["weekday"][h // 24 % 7]
        )
        for t in np.sort(h * 60 + r.integers(0, 60, r.poisson(rate))):
            self._admit(int(t))
        m = math.prod(
            x
            for s, e, x in self.surges.values()
            if s <= h * 60 and (e is None or h * 60 < e)
        )
        if m > 1:  # §4 census surge: extra admissions from their own stream
            r = rng(self.seed, "surge", h)
            for t in np.sort(h * 60 + r.integers(0, 60, r.poisson(rate * (m - 1)))):
                self._admit(int(t), surge=True)
        out = []
        for *_, e in sorted(
            self.buckets.pop(h, []), key=lambda x: x[:3]
        ):  # §4 batch order
            out.append(RawEvent(seq=self.seq, **e))
            self.seq += 1
        return out


def golden_hash(seed: int, hours: int = 48) -> str:
    g, lines = Generator(seed), []
    for _ in range(hours):
        for ev in g.batch():
            d = asdict(ev)
            if d["value"] is not None:
                d["value"] = round(d["value"], 4)
            lines.append(json.dumps(d, sort_keys=True, separators=(",", ":")))
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()
