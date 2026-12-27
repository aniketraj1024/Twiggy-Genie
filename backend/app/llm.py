"""Calls an AI model, with automatic fallback to the next one.

Gemini and Groq both offer the OpenAI-style /chat/completions API, so one small client covers both.
"""
import asyncio
import json
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

import httpx2

from . import config

TIMEOUT = httpx2.Timeout(15, connect=5)  # silence for 15 s means this model is stuck: try the next
MAX_WAIT = 20  # seconds we are willing to wait when every model is briefly rate limited


# Seen once in about 430 eval replies: the model wrote its own reasoning ("The user wants prawn curry.
# Looking at CANNOT BE ORDERED...") as if it were the answer.
_NOTES = re.compile(r"\s*(okay,? |ok,? |so,? )?(the user|looking at (the|cannot|cart|past|usual)|(i|we) (need to|have to|must|should) )", re.I)
_OPENING = 32  # characters held back until we can tell


@dataclass
class Model:
    provider: str
    name: str
    url: str
    key: str
    retry_at: float = 0  # skip this model until then
    last_result: str = "not used yet"


@dataclass
class Reply:
    message: dict  # the assistant message, ready to be sent back as history
    model: str
    input_tokens: int = 0
    output_tokens: int = 0


class ModelError(Exception):
    def __init__(self, message: str, pause: float):
        super().__init__(message)
        self.pause = pause


class NoModelAvailable(Exception):
    pass


_PROVIDERS = {"gemini": (config.GEMINI_BASE_URL, config.GEMINI_API_KEY),
              "groq": (config.GROQ_BASE_URL, config.GROQ_API_KEY)}


def _load_models() -> list[Model]:
    """Models whose provider has a key, in the configured order."""
    models = []
    for entry in config.GENIE_MODELS.split(","):
        provider, _, name = entry.strip().partition("/")
        url, key = _PROVIDERS[provider]
        if key:
            models.append(Model(provider, name, url, key))
    return models


MODELS = _load_models()


def _safe_reason(error: Exception) -> str:
    """Shown on the status page, so it must never contain a key.

    A library's own message can quote the request, headers included, so only its type is kept.
    Provider replies are kept, with our keys removed in case one is echoed back.
    """
    if not isinstance(error, ModelError):
        return type(error).__name__
    text = str(error)
    for model in MODELS:
        text = text.replace(model.key, "[key]")
    return re.sub(r"\borg_\w+", "[account]", text)[:300]


async def complete(messages: list[dict], tools: list[dict], on_text: Callable[[str], Awaitable[None]]) -> Reply:
    """Ask the first available model. on_text receives the reply piece by piece."""
    spoke = False

    async def forward(piece: str):
        nonlocal spoke
        spoke = True
        await on_text(piece)

    for attempt in range(2):
        for model in MODELS:
            if model.retry_at > time.time():
                continue
            try:
                reply = await _call(model, messages, tools, forward)
                model.last_result = "ok"
                return reply
            except (ModelError, httpx2.HTTPError) as error:
                model.last_result = _safe_reason(error)
                model.retry_at = time.time() + getattr(error, "pause", 300)  # no pause given: a timeout or network error
                if spoke:  # half an answer is already on screen: another model would repeat it
                    raise NoModelAvailable("the reply was cut off") from error
        wait = min((m.retry_at for m in MODELS), default=float("inf")) - time.time()
        if attempt or wait > MAX_WAIT:
            break
        await asyncio.sleep(max(wait, 0) + 0.1)
    raise NoModelAvailable("every model is unavailable or out of quota")


def _prepare(messages: list[dict], provider: str) -> list[dict]:
    """Gemini signs its tool calls and wants the signature back; other providers reject the extra field."""
    prepared = []
    for message in messages:
        if message.get("tool_calls"):
            calls = []
            for call in message["tool_calls"]:
                call = dict(call)
                signature = call.pop("extra_content", None)
                if provider == "gemini":
                    # Google's documented placeholder, for calls that another provider made
                    call["extra_content"] = signature or {
                        "google": {"thought_signature": "skip_thought_signature_validator"}}
                calls.append(call)
            message = {**message, "tool_calls": calls}
        prepared.append(message)
    return prepared


def _tools_for(tools: list[dict], provider: str) -> list[dict]:
    """Groq checks tool calls itself and rejects null for an optional field, which its models like to send."""
    if provider != "groq":
        return tools
    adapted = json.loads(json.dumps(tools))
    for tool in adapted:
        schema = tool["function"]["parameters"]
        for name, field_schema in schema.get("properties", {}).items():
            if name not in schema.get("required", []) and isinstance(field_schema.get("type"), str):
                field_schema["type"] = [field_schema["type"], "null"]
                if "enum" in field_schema:
                    field_schema["enum"].append(None)
    return adapted


async def _call(model: Model, messages: list[dict], tools: list[dict], on_text) -> Reply:
    body = {
        "model": model.name, "messages": _prepare(messages, model.provider), "tools": _tools_for(tools, model.provider),
        "stream": True, "stream_options": {"include_usage": True}, "reasoning_effort": "low",
    }
    text, calls, reply = "", [], Reply({}, f"{model.provider}/{model.name}")
    shown = 0  # how much of text has been passed on
    async with httpx2.AsyncClient(timeout=TIMEOUT) as http:
        async with http.stream("POST", model.url + "/chat/completions", json=body,
                               headers={"Authorization": f"Bearer {model.key}"}) as response:
            if response.status_code != 200:
                raise _failure(response, (await response.aread()).decode(errors="replace"))
            async for line in response.aiter_lines():
                if not line.startswith("data:") or line[5:].strip() == "[DONE]":
                    continue
                chunk = json.loads(line[5:])
                if chunk.get("error"):
                    raise ModelError(f"stream error: {chunk['error']}", 30)
                if usage := chunk.get("usage"):
                    reply.input_tokens = usage.get("prompt_tokens") or 0
                    reply.output_tokens = usage.get("completion_tokens") or 0
                for choice in chunk.get("choices") or []:
                    delta = choice.get("delta") or {}
                    if delta.get("content"):
                        text += delta["content"]
                        if len(text) >= _OPENING:
                            if not shown and _NOTES.match(text):
                                raise ModelError("reply began with internal notes", 0)
                            await on_text(text[shown:])
                            shown = len(text)
                    for piece in delta.get("tool_calls") or []:
                        _merge_tool_call(calls, piece)
    if not text and not calls:
        raise ModelError("empty reply", 0)
    if shown < len(text):  # a short reply, or the last piece
        if not shown and _NOTES.match(text):
            raise ModelError("reply began with internal notes", 0)
        await on_text(text[shown:])
    reply.message = {"role": "assistant", "content": text}
    if calls:
        reply.message["tool_calls"] = calls
    return reply


def _merge_tool_call(calls: list[dict], piece: dict) -> None:
    """Tool calls arrive in fragments. Gemini may leave out 'index', so a new id also starts a new call."""
    index = piece.get("index")
    is_new = index >= len(calls) if index is not None else not calls or piece.get("id") not in (None, "", calls[-1]["id"])
    if is_new:
        calls.append({"id": piece.get("id") or f"call_{len(calls)}", "type": "function",
                      "function": {"name": "", "arguments": ""}})
    call = calls[index] if index is not None and index < len(calls) else calls[-1]
    function = piece.get("function") or {}
    call["function"]["name"] += function.get("name") or ""
    call["function"]["arguments"] += function.get("arguments") or ""
    if piece.get("extra_content"):
        call["extra_content"] = piece["extra_content"]


def _failure(response, body: str) -> ModelError:
    """Decide how long to leave this model alone."""
    status = response.status_code
    if status == 429:
        try:
            pause = float(response.headers.get("retry-after", ""))
        except ValueError:
            pause = 30
        if "PerDay" in body or "per day" in body:
            pause = max(pause, 1800)
    elif status in (401, 403, 404):
        pause = 3600  # wrong key or unknown model: waiting a few seconds won't help
    else:
        pause = 10
    return ModelError(f"HTTP {status}: {' '.join(body.split())}", pause)
