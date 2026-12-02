import operator

from canary.models import NormalizedEvent
from canary.rules.patient_state import Patient
from canary.rules.schema import (
    Condition,
    DeltaFromMin,
    MedActive,
    NoResultWithin,
    RatioToFirst,
    ValueCompare,
)

OPS = {">": operator.gt, ">=": operator.ge, "<": operator.lt, "<=": operator.le}


def check(c: Condition, ev: NormalizedEvent, p: Patient) -> bool:
    t = (
        ev.event_time
    )  # patient state holds prior events only; the trigger is observed after evaluation
    match c:
        case ValueCompare():
            return OPS[c.op](ev.value, c.value)
        case DeltaFromMin():
            prior = p.values(c.concept, t - c.window_minutes, t)
            return bool(prior) and round(ev.value - min(prior), 6) >= c.min_increase
        case RatioToFirst():
            first = p.first.get(c.concept)
            return first is not None and round(ev.value / first[1], 6) <= c.max_ratio
        case MedActive():
            start = p.meds.get(c.concept)
            return start is not None and start <= t - (c.min_duration_minutes or 0)
        case NoResultWithin():
            return not p.values(c.concept, t - c.window_minutes, t)
    raise TypeError(c)
