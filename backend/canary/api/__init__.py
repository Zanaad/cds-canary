from contextlib import asynccontextmanager

from fastapi import Request
from starlette.exceptions import HTTPException

from canary.engine import Engine, Runner


def runner(request: Request) -> Runner:
    return request.app.state.runner


@asynccontextmanager
async def live(
    request: Request,
):  # the engine, read under the runner's lock (never mid-step)
    r = runner(request)
    async with r.lock:
        if r.engine is None:
            raise HTTPException(
                503, "no live run: start the replay and wait for warm-up"
            )
        yield r.engine


def require(found, what: str):
    if found is None:
        raise HTTPException(404, f"unknown {what}")
    return found


def fault_timeline(
    eng: Engine, spec
) -> dict:  # ground truth vs what the monitors saw (UI only, never detectors)
    t0 = spec.start_sim_min
    first = next((s.sim_min for s in eng.detectors.signals if s.sim_min >= t0), None)
    incs = [
        i.opened_sim_min
        for i in eng.incidents.incidents.values()
        if i.kind == "malfunction" and i.opened_sim_min >= t0
    ]
    detected = min(incs) if incs else None
    return spec.model_dump() | {
        "status": "scheduled" if eng.now < t0 else "cleared" if spec.end_sim_min is not None and eng.now >= spec.end_sim_min else "active",
        "first_signal_sim_min": first, "incident_sim_min": detected,
        "detected_after_min": None if detected is None else detected - t0,
    }  # fmt: skip


__all__ = ["Engine", "fault_timeline", "live", "require", "runner"]
