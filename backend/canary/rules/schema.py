from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from canary.terminology.registry import Registry

RULES_DIR = Path(__file__).parents[1] / "config" / "rules"
DISCLAIMER = "# EDUCATIONAL SIMULATION — NOT FOR CLINICAL USE"
MINUTES = Field(ge=1, le=2 * 525_600)


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ValueCompare(_Model):
    type: Literal["value_compare"]
    op: Literal[">", ">=", "<", "<="]
    value: float


class DeltaFromMin(_Model):
    type: Literal["delta_from_min"]
    concept: str
    window_minutes: Annotated[int, MINUTES]
    min_increase: float


class RatioToFirst(_Model):
    type: Literal["ratio_to_first"]
    concept: str
    max_ratio: float = Field(gt=0)


class MedActive(_Model):
    type: Literal["med_active"]
    concept: str
    min_duration_minutes: Annotated[int, MINUTES] | None = None


class NoResultWithin(_Model):
    type: Literal["no_result_within"]
    concept: str
    window_minutes: Annotated[int, MINUTES]


Condition = Annotated[
    ValueCompare | DeltaFromMin | RatioToFirst | MedActive | NoResultWithin,
    Field(discriminator="type"),
]
READS_VALUE = {"value_compare", "delta_from_min", "ratio_to_first"}


class Trigger(_Model):
    event_kind: Literal[
        "lab_result", "med_active", "med_order", "admit", "discharge", "chart_open"
    ]
    concept: str | None = None


class Suppress(_Model):
    per_patient_minutes: Annotated[int, MINUTES]


class Rule(_Model):
    id: str = Field(pattern=r"^[A-Z0-9_]+$")
    version: int = Field(ge=1)
    name: str
    criticality: Literal["high", "medium", "low"]
    trigger: Trigger
    conditions: list[Condition] = Field(min_length=1)
    suppress: Suppress | None = None

    @property
    def null_checked(
        self,
    ) -> bool:  # §6: only concept triggers with a condition reading the trigger value
        return self.trigger.concept is not None and any(
            c.type in READS_VALUE for c in self.conditions
        )


def load_rules(registry: Registry, rules_dir: Path = RULES_DIR) -> list[Rule]:
    rules = []
    for path in sorted(rules_dir.glob("*.yaml")):
        text = path.read_text()
        if not text.startswith(DISCLAIMER):
            raise ValueError(f"{path.name}: missing disclaimer header")
        rule = Rule.model_validate(yaml.safe_load(text))
        concepts = {rule.trigger.concept} | {
            getattr(c, "concept", None) for c in rule.conditions
        }
        if unknown := concepts - {None} - registry.active.keys():
            raise ValueError(f"{path.name}: unknown concepts {sorted(unknown)}")
        rules.append(rule)
    return rules
