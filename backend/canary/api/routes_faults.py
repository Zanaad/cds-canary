from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict

from canary.api import live
from canary.models import FaultSpec, FaultType
from canary.pipeline.faults import CATALOG

router = APIRouter(prefix="/api/faults")


class FaultBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: FaultType
    params: dict = {}  # validated per type (pipeline/faults.py)


@router.get("/catalog")
def catalog() -> list[dict]:
    return [
        {
            "type": t,
            "label": label,
            "defaults": model().model_dump(),
            "schema": model.model_json_schema(),
        }
        for t, (label, model) in CATALOG.items()
    ]


@router.get("/active")
async def active(
    request: Request,
) -> list[dict]:  # scheduled, active, or clearing at the next boundary
    async with live(request) as eng:
        return [
            s.model_dump()
            for s in eng.faults.specs.values()
            if s.end_sim_min is None or s.end_sim_min > eng.now
        ]


@router.post("", status_code=201)
async def inject(request: Request, body: FaultBody) -> FaultSpec:
    async with live(request) as eng:
        return eng.inject(body.type, body.params)


@router.delete("/{fault_id}")
async def clear(request: Request, fault_id: str) -> FaultSpec:
    async with live(request) as eng:
        return eng.clear(fault_id)


@router.post("/clear-all")
async def clear_all(request: Request) -> list[FaultSpec]:
    async with live(request) as eng:
        return [
            eng.clear(f)
            for f, s in list(eng.faults.specs.items())
            if s.end_sim_min is None
        ]
