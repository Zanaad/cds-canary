import asyncio
import contextlib
import sys
from contextlib import asynccontextmanager
from http import HTTPStatus
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

from canary.api import (
    routes_faults,
    routes_incidents,
    routes_monitor,
    routes_replay,
    runner,
    sse,
)
from canary.bus import Bus
from canary.db import Store
from canary.engine import Runner
from canary.metrics.prom import render
from canary.pipeline.faults import FaultError
from canary.settings import settings


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.runner = r = Runner(Bus(), Store(settings.db_path))
    yield
    if r.task:
        r.task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await r.task


app = FastAPI(title="CDS Canary", lifespan=lifespan)
for module in (routes_replay, routes_monitor, routes_faults, routes_incidents, sse):
    app.include_router(module.router)


def _error(
    status: int, message: str, details: dict | None = None
) -> JSONResponse:  # §11 envelope
    body = {
        "code": HTTPStatus(status).name,
        "message": message,
        "details": details or {},
    }
    return JSONResponse({"error": body}, status)


@app.exception_handler(HTTPException)
async def http_error(_: Request, exc: HTTPException) -> JSONResponse:
    return _error(exc.status_code, str(exc.detail))


@app.exception_handler(RequestValidationError)
async def invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
    return _error(
        400,
        "invalid request",
        {"errors": [{"loc": e["loc"], "msg": e["msg"]} for e in exc.errors()]},
    )


@app.exception_handler(FaultError)
async def fault_error(_: Request, exc: FaultError) -> JSONResponse:
    return _error(exc.status, str(exc))


@app.get("/metrics", response_class=PlainTextResponse)
async def metrics(request: Request) -> str:
    r = runner(request)
    async with r.lock:
        return render(r.engine)


class SPA(
    StaticFiles
):  # client-side routes (/rules/X) get index.html; /api paths keep their JSON 404
    async def get_response(self, path: str, scope):
        try:
            return await super().get_response(path, scope)
        except HTTPException as e:
            if e.status_code != 404 or path.startswith("api"):
                raise
            return await super().get_response("index.html", scope)


DIST = Path(__file__).parents[2] / "frontend" / "dist"
if DIST.is_dir():
    app.mount("/", SPA(directory=DIST, html=True))

if __name__ == "__main__":
    uvicorn.run(
        "canary.main:app",
        host=settings.host,
        port=settings.port,
        reload="--reload" in sys.argv,
    )
