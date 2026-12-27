import httpx2
import pytest

from app import llm


@pytest.fixture
def model(monkeypatch, fake_ai):
    m = llm.Model("gemini", "g", fake_ai.url, "SECRET-KEY\n")  # a line break makes the header illegal
    monkeypatch.setattr(llm, "MODELS", [m])
    monkeypatch.setattr(llm, "MAX_WAIT", 0)
    return m


async def _ignore(_):
    pass


def _ask():
    import asyncio
    with pytest.raises(llm.NoModelAvailable):
        asyncio.run(llm.complete([{"role": "user", "content": "hi"}], [], _ignore))


def test_library_errors_never_show_the_key(model):
    """This happened: httpx quoted the whole Authorization header in its error message."""
    _ask()
    assert model.last_result == "LocalProtocolError"


def test_keys_echoed_by_a_provider_are_removed(model, monkeypatch):
    async def refuse(*_):
        raise llm.ModelError(f"HTTP 401: bad key {model.key} in organization `org_01abc`", 0)

    monkeypatch.setattr(llm, "_call", refuse)
    _ask()
    assert "SECRET" not in model.last_result and "401" in model.last_result and "org_01abc" not in model.last_result


def test_groq_gets_nullable_optional_fields_and_gemini_does_not():
    tools = [{"type": "function", "function": {"name": "t", "parameters": {"type": "object", "required": ["id"], "properties": {
        "id": {"type": "string"}, "limit": {"type": "integer"}, "mode": {"type": "string", "enum": ["add", "set"]}}}}}]
    groq = llm._tools_for(tools, "groq")[0]["function"]["parameters"]["properties"]
    assert groq == {"id": {"type": "string"}, "limit": {"type": ["integer", "null"]},
                    "mode": {"type": ["string", "null"], "enum": ["add", "set", None]}}
    assert llm._tools_for(tools, "gemini") is tools
    assert tools[0]["function"]["parameters"]["properties"]["limit"] == {"type": "integer"}  # the original is untouched


@pytest.mark.parametrize("text,notes", [
    ("The user wants prawn curry. Looking at CANNOT BE ORDERED", True), ("Okay, the user is asking for dosa", True),
    ("I need to say that it is unsafe", True), ("Looking at the cart, there is nothing", True),
    ("Your usual is 2 dosas", False), ("I found a spicy dosa", False), ("I'm sorry, that has egg", False), ("Look at this!", False), ("We have Jain and gluten-free options", False)])
def test_internal_notes_are_recognised(text, notes):
    assert bool(llm._NOTES.match(text)) is notes
