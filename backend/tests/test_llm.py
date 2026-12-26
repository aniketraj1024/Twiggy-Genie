import httpx2
import pytest

from app import llm


@pytest.fixture
def model(monkeypatch):
    m = llm.Model("gemini", "g", "http://127.0.0.1:1", "SECRET-KEY\n")  # a line break makes the header illegal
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
        raise llm.ModelError(f"HTTP 401: bad key {model.key}", 0)

    monkeypatch.setattr(llm, "_call", refuse)
    _ask()
    assert "SECRET" not in model.last_result and "401" in model.last_result
