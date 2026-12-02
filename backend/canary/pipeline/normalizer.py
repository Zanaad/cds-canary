from canary.models import NormalizedEvent, RawEvent
from canary.terminology.registry import Registry


def normalize(ev: RawEvent, reg: Registry) -> NormalizedEvent:
    concept = reg.lookup(ev.code_system, ev.code) if ev.code is not None else None
    unit_ok = plausible = None
    if concept is not None and ev.value is not None:
        vs = reg.active[concept]
        if vs.allowed_units:
            unit_ok = (
                ev.unit in vs.allowed_units
            )  # §6: units are checked, never converted
        if vs.plausible_range:
            plausible = vs.plausible_range[0] <= ev.value <= vs.plausible_range[1]
    return NormalizedEvent.model_construct(
        **ev.__dict__, concept_id=concept, unit_ok=unit_ok, plausible=plausible
    )
