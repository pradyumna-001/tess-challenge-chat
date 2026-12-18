"""Transient provider retry and vision fallback in llm_stream (issue #10).

NVIDIA NIM intermittently fails vision turns with 503 "content safety
screening is temporarily unavailable" before any token streams. llm_stream
retries once in that case (nothing yielded yet): vision turns retry on the
fallback vision model, other turns retry the same model. Other errors, and
errors after a partial stream, surface immediately.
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


_PRIMARY_VISION = "primary-vision-model"
_FALLBACK_VISION = "fallback-vision-model"


def _vision_state():
    return {
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "descreva a página"},
                    {
                        "type": "image_url",
                        "image_url": {"url": "data:image/png;base64,AAAA"},
                    },
                ],
            }
        ],
        "user_message": "",
    }


@pytest.fixture
def _vision_fallback(monkeypatch):
    monkeypatch.setattr(nodes_mod, "_VISION_FALLBACK_MODEL", _FALLBACK_VISION)


@pytest.mark.asyncio
async def test_vision_503_before_first_token_uses_fallback_model(_vision_fallback):
    client, create = _fake_client([_TRANSIENT_503, _chunks("círculo azul")])
    state = _vision_state()

    deltas = [
        delta
        async for delta, _acc, _calls in llm_stream(
            state, client=client, model=_PRIMARY_VISION
        )
    ]

    assert deltas == ["círculo azul"]
    assert create.await_count == 2
    assert create.call_args_list[0].kwargs["model"] == _PRIMARY_VISION
    assert create.call_args_list[1].kwargs["model"] == _FALLBACK_VISION
    assert state["model_used"] == _FALLBACK_VISION
    assert state["vision_fallback_used"] is True


@pytest.mark.asyncio
async def test_vision_fallback_failure_surfaces_error(_vision_fallback):
    fallback_error = Exception("Error code: 503 - fallback also unavailable")
    client, create = _fake_client([_TRANSIENT_503, fallback_error])
    state = _vision_state()

    with pytest.raises(Exception, match="fallback also unavailable"):
        async for _ in llm_stream(state, client=client, model=_PRIMARY_VISION):
            pass

    assert create.await_count == 2
    assert create.call_args_list[1].kwargs["model"] == _FALLBACK_VISION


@pytest.mark.asyncio
async def test_vision_error_after_first_token_does_not_fall_back(_vision_fallback):
    async def _partial_then_fail():
        yield _chunk("par")
        raise _TRANSIENT_503

    client, create = _fake_client([_partial_then_fail()])
    state = _vision_state()

    seen = []
    with pytest.raises(Exception, match="503"):
        async for delta, _acc, _calls in llm_stream(
            state, client=client, model=_PRIMARY_VISION
        ):
            seen.append(delta)

    assert seen == ["par"]
    assert create.await_count == 1
    assert state["model_used"] == _PRIMARY_VISION
    assert not state.get("vision_fallback_used")


@pytest.mark.asyncio
async def test_vision_non_transient_error_does_not_fall_back(_vision_fallback):
    client, create = _fake_client([ValueError("boom")])
    state = _vision_state()

    with pytest.raises(ValueError, match="boom"):
        async for _ in llm_stream(state, client=client, model=_PRIMARY_VISION):
            pass

    assert create.await_count == 1
    assert not state.get("vision_fallback_used")


@pytest.mark.asyncio
async def test_text_turn_503_retries_same_model_not_fallback(_vision_fallback):
    client, create = _fake_client([_TRANSIENT_503, _chunks("ok")])
    state = {"messages": [], "user_message": "oi"}

    deltas = [
        delta
        async for delta, _acc, _calls in llm_stream(
            state, client=client, model="text-model"
        )
    ]

    assert deltas == ["ok"]
    assert create.await_count == 2
    assert create.call_args_list[0].kwargs["model"] == "text-model"
    assert create.call_args_list[1].kwargs["model"] == "text-model"
    assert state["model_used"] == "text-model"
    assert not state.get("vision_fallback_used")
