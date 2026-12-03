import asyncio
import json

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from canary.api import runner

router = APIRouter()
HEARTBEAT = 15  # seconds


def _frame(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"


@router.get("/api/stream")
async def stream(request: Request) -> StreamingResponse:
    r = runner(request)
    q = r.bus.subscribe()

    async def frames():
        try:
            yield _frame("replay.state", r.info())
            while (
                q in r.bus.queues
            ):  # dropped by the bus when it falls 1,000 messages behind
                try:
                    yield _frame(*await asyncio.wait_for(q.get(), HEARTBEAT))
                except TimeoutError:
                    yield _frame(
                        "heartbeat",
                        {
                            "run_id": r.run_id,
                            "sim_min": r.engine.now if r.engine else None,
                        },
                    )
        finally:
            r.bus.unsubscribe(q)

    return StreamingResponse(
        frames(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"}
    )
