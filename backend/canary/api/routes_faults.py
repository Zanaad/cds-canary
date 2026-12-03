from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict

from canary.api import fault_timeline, live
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
        {"type": t, "label": label, "mechanism": mechanism, "expected": expected,
         "defaults": model().model_dump(), "schema": model.model_json_schema()}
        for t, (label, model, mechanism, expected) in CATALOG.items()
    ]  # fmt: skip


@router.get("/active")
async def active(
    request: Request,
) -> list[dict]:  # every fault of the run, newest first, with its detection timeline
    async with live(request) as eng:
        return [fault_timeline(eng, s) for s in reversed(eng.faults.specs.values())]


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
