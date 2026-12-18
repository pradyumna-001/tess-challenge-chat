"""Transient provider retry in llm_stream (issue #10 mitigation).

NVIDIA NIM intermittently fails vision turns with 503 "content safety
screening is temporarily unavailable" before any token streams. llm_stream
retries once in that case (nothing yielded yet); other errors, and errors
after a partial stream, surface immediately.
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import app.graph.nodes as nodes_mod
from app.graph.nodes import llm_stream

_TRANSIENT_503 = Exception(
    "Error code: 503 - {'error': {'message': "
    "'content safety screening is temporarily unavailable'}}"
)


def _chunk(text: str, tokens: int = 7):
    return SimpleNamespace(
        usage=SimpleNamespace(total_tokens=tokens),
        choices=[
            SimpleNamespace(
                delta=SimpleNamespace(content=text, tool_calls=None)
            )
        ],
    )


async def _chunks(*texts: str):
    for text in texts:
        yield _chunk(text)


def _fake_client(side_effect):
    create = AsyncMock(side_effect=side_effect)
    return SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create))
    ), create


@pytest.fixture(autouse=True)
def _no_retry_delay(monkeypatch):
    monkeypatch.setattr(nodes_mod, "_TRANSIENT_RETRY_DELAY_SECONDS", 0)


@pytest.mark.asyncio
async def test_transient_503_before_first_token_retries_once():
    client, create = _fake_client([_TRANSIENT_503, _chunks("ok")])
    state = {"messages": [], "user_message": "descreva a página"}

    deltas = [delta async for delta, _acc, _calls in llm_stream(state, client=client)]

    assert deltas == ["ok"]
    assert create.await_count == 2
    assert state["tokens_used"] == 7


@pytest.mark.asyncio
async def test_non_transient_error_does_not_retry():
    client, create = _fake_client([ValueError("boom")])
    state = {"messages": [], "user_message": "oi"}

    with pytest.raises(ValueError, match="boom"):
        async for _ in llm_stream(state, client=client):
            pass

    assert create.await_count == 1


@pytest.mark.asyncio
async def test_transient_error_after_partial_stream_does_not_retry():
    async def _partial_then_fail():
        yield _chunk("par")
        raise _TRANSIENT_503

    client, create = _fake_client([_partial_then_fail()])
    state = {"messages": [], "user_message": "oi"}

    seen = []
    with pytest.raises(Exception, match="503"):
        async for delta, _acc, _calls in llm_stream(state, client=client):
            seen.append(delta)

    assert seen == ["par"]
    assert create.await_count == 1
