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


__all__ = ["Engine", "live", "require", "runner"]
