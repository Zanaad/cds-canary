from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field

PATH = Path(__file__).parents[1] / "config" / "valuesets.yaml"


class ValueSet(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    concept: str
    version: int = Field(1, ge=1)
    author: str = "analyst"
    codes: list[str] = Field(min_length=1)  # "SYSTEM:code"
    allowed_units: list[str] = []
    plausible_range: tuple[float, float] | None = None


class Registry:
    def __init__(self, sets: list[ValueSet]):
        self.versions = {s.concept: [s] for s in sets}
        self._reindex()

    @classmethod
    def load(cls, path: Path = PATH) -> "Registry":
        return cls(
            [
                ValueSet(concept=k, **v)
                for k, v in yaml.safe_load(path.read_text()).items()
            ]
        )

    def _reindex(self) -> None:
        self.active = {c: vs[-1] for c, vs in self.versions.items()}
        self.index = {
            tuple(code.split(":", 1)): c
            for c, s in self.active.items()
            for code in s.codes
        }

    def lookup(self, system: str, code: str) -> str | None:
        return self.index.get((system, code))

    def update(self, concept: str, **changes) -> ValueSet:
        cur = self.active[concept]
        new = ValueSet.model_validate(
            {
                **cur.model_dump(),
                **changes,
                "version": cur.version + 1,
                "author": "analyst",
            }
        )
        self.versions[concept].append(new)
        self._reindex()
        return new
