from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel


# Per-event types are slotted dataclasses: they are generated internally (no validation needed) and built
# ~10^5 times per sim-month, where pydantic construction dominated runtime (docs/DECISIONS.md).
@dataclass(slots=True, kw_only=True)
class RawEvent:
    seq: int
    event_id: str
    feed: Literal["lab", "pharmacy", "adt"]
    kind: Literal[
        "lab_result", "med_active", "med_order", "admit", "discharge", "chart_open"
    ]
    patient_id: str
    encounter_id: str
    code_system: Literal["LOINC", "RXNORM", "LOCAL", "NONE"]
    code: str | None
    value: float | None
    unit: str | None
    event_time: int  # sim_min
    ingest_time: int
    attrs: dict = field(default_factory=dict)  # e.g. start_sim_min, historical
    fault_tags: list[str] = field(
        default_factory=list
    )  # ground truth — detectors must never read


@dataclass(slots=True, kw_only=True)
class NormalizedEvent(RawEvent):
    concept_id: str | None = None
    unit_ok: bool | None = None
    plausible: bool | None = None


@dataclass(slots=True, kw_only=True)
class RuleEvaluation:
    rule_id: str
    rule_version: int
    event_seq: int
    patient_id: str
    sim_min: int
    outcome: Literal["fired", "not_met", "suppressed", "skipped_missing_input", "error"]
    error_code: str | None = None


class Signal(BaseModel):
    signal_id: str
    detector: str
    scope_type: Literal["rule", "concept", "feed", "valueset"]
    scope_id: str
    sim_min: int
    statistic: float
    threshold: float
    direction: Literal["up", "down", "none"]
    observed: float | None
    expected: float | None
    details: dict
    severity_hint: Literal["SEV1", "SEV2", "SEV3", "NOTICE"]
