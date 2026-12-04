from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel


# Per-event types are slotted dataclasses: they are generated internally (no validation needed) and built
# ~10^5 times per sim-month, where pydantic construction dominated runtime (TECHNICAL_DESIGN.md §5).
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


Severity = Literal["SEV1", "SEV2", "SEV3", "NOTICE"]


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
    severity_hint: Severity


FaultType = Literal[
    "CODE_REMAP", "MISSING_FIELD", "UNIT_MISMATCH", "THRESHOLD_MUTATION", "FEED_INTERRUPTION",
    "LATENCY", "TERMINOLOGY_DRIFT", "PARTIAL_INGESTION", "CENSUS_SURGE",
]  # fmt: skip


class FaultSpec(BaseModel):
    fault_id: str
    type: FaultType
    params: dict
    start_sim_min: int
    end_sim_min: int | None = None
    source: Literal["ui", "scenario"]


class Incident(BaseModel):
    incident_id: str
    status: Literal["open", "acknowledged", "resolved"] = "open"
    kind: Literal["malfunction", "population_shift_notice"]
    severity: Severity
    title: str
    root_node: str
    affected_rules: list[str] = []
    at_risk_rules: list[str] = []
    affected_concepts: list[str] = []
    affected_feeds: list[str] = []
    opened_sim_min: int
    updated_sim_min: int
    resolved_sim_min: int | None = None
    signal_ids: list[str] = []
    triage: dict | None = None
    narrative: dict | None = None
    merged_into: str | None = None  # set when absorbed by a feed-wide incident (§8)
