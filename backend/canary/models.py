from typing import Literal

from pydantic import BaseModel


class RawEvent(BaseModel):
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
    attrs: dict = {}  # e.g. start_sim_min, historical
    fault_tags: list[str] = []  # ground truth — detectors must never read


class NormalizedEvent(RawEvent):
    concept_id: str | None
    unit_ok: bool | None
    plausible: bool | None


class RuleEvaluation(BaseModel):
    rule_id: str
    rule_version: int
    event_seq: int
    patient_id: str
    sim_min: int
    outcome: Literal["fired", "not_met", "suppressed", "skipped_missing_input", "error"]
    error_code: str | None = None
