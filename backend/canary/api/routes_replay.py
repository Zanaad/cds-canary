from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field

from canary.api import require, runner
from canary.settings import settings

router = APIRouter(prefix="/api")


class StartBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario_id: Literal["live"] = "live"  # eval scenarios arrive in Phase 7
    seed: int = Field(default_factory=lambda: settings.default_seed, ge=0, le=2**31 - 1)


class SpeedBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    speed: Literal[5, 15, 30, 60, 120, 360]


@router.get("/health")
def health(request: Request) -> dict:
    return {"status": "ok", "replay_state": runner(request).state}


@router.get("/replay")
def replay(request: Request) -> dict:
    return runner(request).info()


@router.post("/replay/start")
async def start(request: Request, body: StartBody | None = None) -> dict:
    body = body or StartBody()
    return await runner(request).start(body.seed, body.scenario_id)


@router.post("/replay/pause")
async def pause(request: Request) -> dict:
    return await runner(request).pause()


@router.post("/replay/resume")
async def resume(request: Request) -> dict:
    return await runner(request).resume()


@router.post("/replay/reset")
async def reset(request: Request) -> dict:
    return await runner(request).reset()


@router.put("/replay/speed")
def speed(request: Request, body: SpeedBody) -> dict:
    return runner(request).set_speed(body.speed)


@router.get("/runs/{run_id}/journal")
def journal(request: Request, run_id: int) -> list[dict]:
    return require(runner(request).store.journal(run_id), "run")
