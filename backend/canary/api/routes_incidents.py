from typing import Literal

from fastapi import APIRouter, Request
from starlette.exceptions import HTTPException

from canary.api import fault_timeline, live, require

router = APIRouter(prefix="/api/incidents")


@router.get("")
async def incidents(
    request: Request, status: Literal["open", "resolved", "all"] = "all"
) -> list[dict]:
    async with live(request) as eng:
        out = [
            i
            for i in eng.incidents.incidents.values()
            if status == "all" or (i.status == "resolved") == (status == "resolved")
        ]
        return [i.model_dump() for i in sorted(out, key=lambda i: -i.opened_sim_min)]


@router.get("/{incident_id}")
async def incident(request: Request, incident_id: str) -> dict:
    async with live(request) as eng:
        inc = require(eng.incidents.incidents.get(incident_id), "incident")
        sigs = [
            eng.incidents.signals[s].model_dump()
            | {"active": eng.detectors.is_active(s)}
            for s in inc.signal_ids
        ]
        end = inc.resolved_sim_min or eng.now
        truth = [fault_timeline(eng, f) for f in eng.faults.specs.values()
                 if f.start_sim_min <= end and (f.end_sim_min is None or f.end_sim_min >= inc.opened_sim_min - 180)]  # fmt: skip
        return inc.model_dump() | {"signals": sigs, "ground_truth": truth}


async def _set(request: Request, incident_id: str, status: str) -> dict:
    async with live(request) as eng:
        inc = require(eng.incidents.incidents.get(incident_id), "incident")
        if inc.status == "resolved" or inc.status == status:
            raise HTTPException(409, f"incident is already {inc.status}")
        return eng.incidents.set_status(incident_id, status, eng.now).model_dump()


@router.post("/{incident_id}/ack")
async def ack(request: Request, incident_id: str) -> dict:
    return await _set(request, incident_id, "acknowledged")


@router.post("/{incident_id}/resolve")
async def resolve(request: Request, incident_id: str) -> dict:
    return await _set(request, incident_id, "resolved")
