from typing import Literal, get_args

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from canary.models import FaultSpec, RawEvent
from canary.rules.schema import Rule
from canary.sim.rng import rng

LAB = Literal[
    "potassium_serum", "creatinine_serum", "glucose_serum", "sodium_serum",
    "platelets_blood", "hemoglobin_blood", "lactate",
]  # fmt: skip
EMITTED = Literal[
    "LOINC:2823-3", "LOINC:6298-4", "LOINC:2160-0", "LOINC:2345-7", "LOINC:2339-0", "LOINC:2951-2",
    "LOINC:777-3", "LOINC:718-7", "LOINC:2524-7", "LOINC:32693-4", "RXNORM:703", "RXNORM:5224",
]  # fmt: skip
UNITS = {
    "glucose_serum": (1 / 18.016, "mmol/L", 1),
    "creatinine_serum": (88.4, "umol/L", 0),
}
PIPELINE = (  # §9 stage order
    "FEED_INTERRUPTION", "PARTIAL_INGESTION", "CODE_REMAP", "MISSING_FIELD", "UNIT_MISMATCH", "LATENCY",
)  # fmt: skip


class FaultError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class _P(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class CodeRemap(_P):
    concept: Literal[
        "potassium_serum", "creatinine_serum", "glucose_serum", "sodium_serum", "platelets_blood", "lactate"
    ] = "potassium_serum"  # fmt: skip
    fraction: float = Field(1.0, gt=0, le=1)
    code: str = Field("LAB:K2", pattern=r"^LAB:[A-Z0-9]{1,12}$")


class MissingField(_P):
    concept: LAB = "creatinine_serum"
    fraction: float = Field(0.8, gt=0, le=1)


class UnitMismatch(_P):
    concept: Literal["glucose_serum", "creatinine_serum"] = "glucose_serum"


class ThresholdMutation(_P):
    rule: Literal["HYPERK_001", "HYPOGLY_001", "LACT_001"] = "HYPERK_001"
    factor: float = Field(10.0, ge=0.05, le=20)


class FeedInterruption(_P):
    feed: Literal["lab", "pharmacy"] = "lab"
    concept: LAB | Literal["amiodarone", "heparin", "misc_meds"] | None = None


class Latency(_P):
    feed: Literal["lab"] = "lab"
    delay_minutes: int = Field(240, ge=15, le=720)
    ramp_minutes: int = Field(60, ge=1, le=240)


class TerminologyDrift(_P):
    code: EMITTED = "RXNORM:703"
    digit: int = Field(0, ge=0, le=9)  # the broken code is the old one plus this digit


class PartialIngestion(_P):
    feed: Literal["lab"] = "lab"
    fraction: float = Field(0.4, gt=0, lt=1)


class CensusSurge(_P):
    multiplier: float = Field(1.4, gt=1, le=3)


CATALOG: dict[str, tuple[str, type[_P], str, str]] = {  # §9 presets (= each model's defaults): mechanism, expected
    "CODE_REMAP": ("Remap potassium code", CodeRemap,
                   "Potassium results arrive with the local code LAB:K2.", "unmapped(lab) + novel code → root potassium"),
    "MISSING_FIELD": ("Null creatinine values (80%)", MissingField,
                      "80% of creatinine results arrive without a value.", "null(creatinine), exec errors(AKI)"),
    "UNIT_MISMATCH": ("Glucose switches to mmol/L", UnitMismatch,
                      "Glucose values ÷ 18.016, unit mmol/L; rules do not convert units.", "unit(glucose) → HYPOGLY storm"),
    "THRESHOLD_MUTATION": ("Threshold typo 6.0 → 60", ThresholdMutation,
                           "HYPERK_001 gets a new version with threshold × 10.", "config guardrail + canary diff"),
    "FEED_INTERRUPTION": ("Lab interface down", FeedInterruption,
                          "Every lab message is dropped.", "feed silence(lab); all rules at risk"),
    "LATENCY": ("Lab interface delayed 4 h", Latency,
                "Lab delay ramps from 0 to 240 min over 60 min.", "lag(lab)"),
    "TERMINOLOGY_DRIFT": ("Pharmacy update breaks amiodarone mapping", TerminologyDrift,
                          "The amiodarone value set replaces 703 with 7030; the feed still sends 703.",
                          "canary diff / mapping regression → root amiodarone value set"),
    "PARTIAL_INGESTION": ("Lab drops 40% of messages", PartialIngestion,
                          "40% of lab messages are dropped at random.", "volume down on lab concepts → feed volume"),
    "CENSUS_SURGE": ("Control: flu surge +40% admissions", CensusSurge,
                     "40% more admissions; nothing is broken.", "population-shift notice only, no malfunction"),
}  # fmt: skip


def sample(type_: str, r: np.random.Generator) -> dict:
    """Random target and magnitude from the §9 training/evaluation ranges."""
    pick = lambda xs: xs[int(r.integers(len(xs)))]
    u = lambda a, b: round(float(r.uniform(a, b)), 3)
    match type_:
        case "CODE_REMAP":
            code = "".join(pick("ABCDEFGHJKLMNPQRSTUVWXYZ0123456789") for _ in range(4))
            return {"concept": pick(get_args(CodeRemap.model_fields["concept"].annotation)),
                    "fraction": u(0.5, 1.0), "code": f"LAB:{code}"}  # fmt: skip
        case "MISSING_FIELD":
            return {"concept": pick(get_args(LAB)), "fraction": u(0.3, 1.0)}
        case "UNIT_MISMATCH":
            return {"concept": pick(list(UNITS))}
        case "THRESHOLD_MUTATION":
            rules = get_args(ThresholdMutation.model_fields["rule"].annotation)
            return {"rule": pick(rules), "factor": pick([0.1, 10.0, 0.8, 1.25])}
        case "FEED_INTERRUPTION":  # whole feed or one emitted concept, 50/50
            feed = pick(["lab", "pharmacy"])
            concepts = (
                get_args(LAB)
                if feed == "lab"
                else ("amiodarone", "heparin", "misc_meds")
            )
            return {
                "feed": feed,
                "concept": pick(concepts) if r.random() < 0.5 else None,
            }
        case "LATENCY":
            return {"delay_minutes": int(r.integers(60, 361)), "ramp_minutes": 60}
        case "TERMINOLOGY_DRIFT":
            return {"code": pick(get_args(EMITTED)), "digit": int(r.integers(10))}
        case "PARTIAL_INGESTION":
            return {"fraction": u(0.2, 0.6)}
        case "CENSUS_SURGE":
            return {"multiplier": u(1.2, 1.6)}
    raise FaultError(400, f"unknown fault type {type_}")


def make_spec(
    type_: str, params: dict, fault_id: str, start: int, source: str
) -> FaultSpec:
    if type_ not in CATALOG:
        raise FaultError(400, f"unknown fault type {type_}")
    try:
        p = CATALOG[type_][1].model_validate(params).model_dump()
    except ValidationError as e:
        raise FaultError(400, str(e)) from None
    return FaultSpec(
        fault_id=fault_id, type=type_, params=p, start_sim_min=start, source=source
    )


def target(spec: FaultSpec) -> str:  # §9: at most one fault per type + target
    p = spec.params
    return (
        p.get("concept")
        or p.get("rule")
        or p.get("code")
        or p.get("feed")
        or "admissions"
    )


def mutate(
    rule: Rule, factor: float, version: int
) -> Rule:  # THRESHOLD_MUTATION: scale value_compare thresholds
    conds = [
        c.model_copy(update={"value": round(c.value * factor, 6)})
        if c.type == "value_compare"
        else c
        for c in rule.conditions
    ]
    return rule.model_copy(update={"version": version, "conditions": conds})


class Faults:
    """Pipeline fault stages, applied to each event at release (ingest) time."""

    def __init__(self, seed: int):
        self.seed = seed
        self.specs: dict[str, FaultSpec] = {}  # every fault ever scheduled
        self.active: dict[str, FaultSpec] = {}
        self.pipeline: list[tuple[FaultSpec, object, set | None, list]] = []

    def start(self, spec: FaultSpec, codes: set[tuple[str, str]] | None) -> None:
        self.active[spec.fault_id] = spec
        if spec.type in PIPELINE:
            self.pipeline.append(
                (spec, rng(self.seed, f"fault:{spec.fault_id}"), codes, [None, False])
            )
            self.pipeline.sort(key=lambda x: PIPELINE.index(x[0].type))

    def stop(self, fault_id: str) -> None:
        self.active.pop(fault_id, None)
        self.pipeline = [x for x in self.pipeline if x[0].fault_id != fault_id]

    def stage(self, ev: RawEvent) -> RawEvent | None:
        """Returns None to drop; a LATENCY stage may raise ingest_time (the caller re-queues)."""
        if any(t.startswith("LATENCY:") for t in ev.fault_tags):
            return ev  # already staged before its delay
        for spec, r, codes, memo in self.pipeline:
            p, tag = spec.params, f"{spec.type}:{spec.fault_id}"
            mine = (
                (ev.code_system, ev.code) in codes
                if codes is not None
                else ev.feed == p.get("feed")
            )
            if not mine:
                continue
            match spec.type:
                case "FEED_INTERRUPTION":
                    return None
                case (
                    "PARTIAL_INGESTION"
                ):  # drop whole messages: one draw per (encounter, ingest time)
                    if (msg := (ev.encounter_id, ev.ingest_time)) != memo[0]:
                        memo[0], memo[1] = msg, r.random() < p["fraction"]
                    if memo[1]:
                        return None
                case "CODE_REMAP" if r.random() < p["fraction"]:
                    ev.code_system, ev.code = "LOCAL", p["code"]
                    ev.fault_tags.append(tag)
                case "MISSING_FIELD" if (
                    ev.value is not None and r.random() < p["fraction"]
                ):
                    ev.value = None
                    ev.fault_tags.append(tag)
                case "UNIT_MISMATCH" if ev.value is not None:
                    factor, unit, decimals = UNITS[p["concept"]]
                    ev.value, ev.unit = round(ev.value * factor, decimals), unit
                    ev.fault_tags.append(tag)
                case "LATENCY":  # delay ramps 0 → max over ramp_minutes (a step would look like an outage)
                    ramp = min(
                        1.0, (ev.ingest_time - spec.start_sim_min) / p["ramp_minutes"]
                    )
                    if (delay := round(p["delay_minutes"] * ramp)) > 0:
                        ev.ingest_time += delay
                        ev.fault_tags.append(tag)
        return ev
