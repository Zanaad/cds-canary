from bisect import insort
from dataclasses import dataclass, field

from canary.models import NormalizedEvent

KEEP_MIN = 14 * 1440  # §6 state bound; historical values are kept for the encounter
EVICT_AFTER_DISCHARGE = 1440


@dataclass(slots=True)
class Patient:
    labs: dict[str, list[tuple[int, float, bool]]] = field(
        default_factory=dict
    )  # (event_time, value, historical)
    first: dict[str, tuple[int, float]] = field(default_factory=dict)
    meds: dict[str, int] = field(default_factory=dict)  # concept -> start sim_min
    fired: dict[str, int] = field(
        default_factory=dict
    )  # rule id -> event_time of last firing
    discharged_at: int | None = None

    def values(self, concept: str, lo: int, hi: int) -> list[float]:
        return [v for t, v, _ in self.labs.get(concept, ()) if lo <= t <= hi]

    def observe(self, ev: NormalizedEvent) -> None:
        c, t = ev.concept_id, ev.event_time
        if ev.kind == "discharge":
            self.discharged_at = t
        elif c is None:
            return
        elif ev.kind == "lab_result" and ev.value is not None:
            insort(
                self.labs.setdefault(c, []),
                (t, ev.value, bool(ev.attrs.get("historical"))),
            )
            if c not in self.first or t < self.first[c][0]:
                self.first[c] = (t, ev.value)
        elif ev.kind in (
            "med_active",
            "med_order",
        ):  # §4: an order makes the med active
            start = ev.attrs.get("start_sim_min", t)
            self.meds[c] = min(start, self.meds.get(c, start))


class PatientStore:
    def __init__(self) -> None:
        self.patients: dict[str, Patient] = {}

    def get(self, encounter_id: str) -> Patient:
        p = self.patients.get(encounter_id)
        if p is None:
            p = self.patients[encounter_id] = Patient()
        return p

    def prune(self, now: int) -> None:
        for enc, p in list(self.patients.items()):
            if (
                p.discharged_at is not None
                and p.discharged_at < now - EVICT_AFTER_DISCHARGE
            ):
                del self.patients[enc]
                continue
            for c, rows in p.labs.items():
                if rows and rows[0][0] < now - KEEP_MIN:
                    p.labs[c] = [
                        row for row in rows if row[2] or row[0] >= now - KEEP_MIN
                    ]
