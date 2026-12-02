import sys
from http import HTTPStatus
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

from canary.settings import settings

app = FastAPI(title="CDS Canary")


@app.exception_handler(HTTPException)
async def http_error(_: Request, exc: HTTPException) -> JSONResponse:
    body = {
        "code": HTTPStatus(exc.status_code).name,
        "message": str(exc.detail),
        "details": {},
    }
    return JSONResponse({"error": body}, exc.status_code)  # §11 envelope


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok", "replay_state": "IDLE"}  # replay engine arrives in Phase 4


DIST = Path(__file__).parents[2] / "frontend" / "dist"
if DIST.is_dir():
    app.mount("/", StaticFiles(directory=DIST, html=True))

if __name__ == "__main__":
    uvicorn.run(
        "canary.main:app",
        host=settings.host,
        port=settings.port,
        reload="--reload" in sys.argv,
    )
