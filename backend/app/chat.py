"""HTTP side of Genie: streaming chat, chat history, and live order tracking.

Streams use Server-Sent Events: one "data: {json}" line per event.
"""
import asyncio
import json
import logging
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, Field

from . import genie, llm, orders
from .users import CurrentUser, _bearer

router = APIRouter(prefix="/api")
log = logging.getLogger("genie")
_busy: set[str] = set()  # users with an answer in progress
_running: set[asyncio.Task] = set()  # keeps tasks alive until they finish


class ChatRequest(BaseModel):
    session_id: UUID
    message: str = Field(min_length=1, max_length=1000)


def _sse(events) -> StreamingResponse:
    async def lines():
        async for event in events:
            yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

    # These headers stop proxies from holding the stream back
    return StreamingResponse(lines(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"})


@router.post("/chat")
async def chat(body: ChatRequest, user: CurrentUser,
               creds: Annotated[HTTPAuthorizationCredentials, Depends(_bearer)]) -> StreamingResponse:
    """Events: text (a piece of the AI's reply), message (written by our code), tool_start, tool_end,
    cart, preview, second_confirmation, order, error, done."""
    key = str(user["id"])
    if key in _busy:
        raise HTTPException(409, "Genie is still answering your last message")
    _busy.add(key)
    queue: asyncio.Queue[dict | None] = asyncio.Queue()

    async def work():
        # A separate task, so closing the browser tab cannot stop an order halfway.
        try:
            await genie.Turn(user, creds.credentials, body.session_id, body.message, queue.put).run()
        except Exception:
            log.exception("chat turn failed")
            await queue.put({"type": "error", "message": "Something went wrong. Please try again."})
        finally:
            _busy.discard(key)
            await queue.put(None)

    task = asyncio.create_task(work())
    _running.add(task)
    task.add_done_callback(_running.discard)

    async def events():
        while (event := await queue.get()) is not None:
            yield event

    return _sse(events())


@router.get("/chat/{session_id}")
def history(session_id: UUID, user: CurrentUser) -> list[dict]:
    """The visible part of a conversation, for reloading the page."""
    return [{"role": m["role"], "text": m["content"], "pending": "pending" in (m.get("meta") or {})} for m in genie.load_history(user["id"], session_id)
            if m["role"] in ("user", "assistant") and m.get("content")]


@router.get("/orders/{order_id}/events")
async def order_events(order_id: str, user: CurrentUser) -> StreamingResponse:
    """Pushes the order each time its status or remaining time changes, until it is delivered or cancelled."""
    first = await asyncio.to_thread(orders.track_order, user["id"], order_id)  # a 404 is raised before streaming starts

    async def events():
        order, sent = first, None
        while True:
            if (order.status, order.minutes_left) != sent:
                sent = (order.status, order.minutes_left)
                yield {"type": "order", "order": order.model_dump(mode="json")}
            if order.status in ("DELIVERED", "CANCELLED"):
                return
            await asyncio.sleep(3)
            order = await asyncio.to_thread(orders.track_order, user["id"], order_id)

    return _sse(events())


@router.get("/genie/status")
def status(_: CurrentUser) -> list[dict]:
    """Which AI models are configured and how their last call went. Never includes keys."""
    return [{"model": f"{m.provider}/{m.name}", "last_result": m.last_result} for m in llm.MODELS]
