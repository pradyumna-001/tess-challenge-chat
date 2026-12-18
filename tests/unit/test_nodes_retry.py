"""Transient provider retry and vision fallback in llm_stream (issue #10).

NVIDIA NIM intermittently fails vision turns with 503 "content safety
screening is temporarily unavailable" before any token streams. llm_stream
retries once in that case (nothing yielded yet): vision turns retry on the
fallback vision model, other turns retry the same model. Other errors, and
errors after a partial stream, surface immediately. A fallback failure
(including a 410 from a reserve model past end of life) surfaces chained
to the original 503.

A provider attempt that hangs instead of erroring (18/12/2026 re-proofs:
~4–5 minutes on "Digitando…" until the proxy dropped the stream) is
bounded per attempt: exceeding the first-token/stall/attempt budget
raises ProviderTimeoutError, which the retry treats as transient exactly
like the 503 path — but only before the first token; a stalled partial
stream surfaces the timeout without replay.
"""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import app.graph.nodes as nodes_mod
from app.graph.nodes import ProviderTimeoutError, llm_stream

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


def test_default_vision_fallback_model_is_verified_reserve():
    """The shipped default must be a living, different-family VLM.

    The previous default (nvidia/nemotron-nano-12b-v2-vl) reached end of
    life on 2026-08-26 and answers 410 Gone, which the 18/12/2026 live
    re-proof exposed. z-ai/glm-5.3-flash was verified as a live free
    endpoint (Multimodal / Image-to-Text) on build.nvidia.com on
    2026-12-18.
    """
    from app.core.config import Settings

    default = Settings.model_fields["NVIDIA_VISION_FALLBACK_MODEL"].default
    vision_default = Settings.model_fields["NVIDIA_VISION_MODEL"].default

    assert default == "z-ai/glm-5.3-flash"
    assert default != vision_default


@pytest.mark.asyncio
async def test_vision_fallback_model_gone_surfaces_chained(_vision_fallback):
    gone = Exception(
        "Error code: 410 - {'error': {'message': \"The model "
        "'fallback-vision-model' has reached its end of life\"}}"
    )
    client, create = _fake_client([_TRANSIENT_503, gone])
    state = _vision_state()

    with pytest.raises(Exception, match="410") as excinfo:
        async for _ in llm_stream(state, client=client, model=_PRIMARY_VISION):
            pass

    assert create.await_count == 2
    assert create.call_args_list[1].kwargs["model"] == _FALLBACK_VISION
    # The 410 surfaces legibly, chained to the original 503.
    assert excinfo.value.__cause__ is _TRANSIENT_503


# --- Per-attempt timeouts (issue #10 hang) ----------------------------------
#
# The 18/12/2026 re-proofs after PR #121 hung ~4–5 minutes with no
# exception, so the fallback never triggered. These tests pin the
# bounded-attempt behavior with tiny budgets: a hang raises
# ProviderTimeoutError and flows through the same retry/fallback rules
# as the 503 path.


@pytest.fixture
def _fast_timeouts(monkeypatch):
    monkeypatch.setattr(nodes_mod, "_FIRST_TOKEN_TIMEOUT_SECONDS", 0.05)
    monkeypatch.setattr(nodes_mod, "_RETRY_FIRST_TOKEN_TIMEOUT_SECONDS", 0.05)
    monkeypatch.setattr(nodes_mod, "_STREAM_STALL_TIMEOUT_SECONDS", 0.05)
    monkeypatch.setattr(nodes_mod, "_ATTEMPT_TIMEOUT_SECONDS", 1.0)


async def _hanging_chunks():
    await asyncio.Event().wait()
    yield _chunk("never")  # pragma: no cover - unreachable


@pytest.mark.asyncio
async def test_vision_first_token_timeout_uses_fallback_model(
    _vision_fallback, _fast_timeouts
):
    client, create = _fake_client([_hanging_chunks(), _chunks("círculo azul")])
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
async def test_vision_fallback_timeout_surfaces_chained(
    _vision_fallback, _fast_timeouts
):
    client, create = _fake_client([_hanging_chunks(), _hanging_chunks()])
    state = _vision_state()

    with pytest.raises(ProviderTimeoutError, match="timed out") as excinfo:
        async for _ in llm_stream(state, client=client, model=_PRIMARY_VISION):
            pass

    assert create.await_count == 2
    assert create.call_args_list[1].kwargs["model"] == _FALLBACK_VISION
    # The fallback timeout surfaces legibly, chained to the primary one.
    assert isinstance(excinfo.value.__cause__, ProviderTimeoutError)


@pytest.mark.asyncio
async def test_text_first_token_timeout_retries_same_model(
    _vision_fallback, _fast_timeouts
):
    client, create = _fake_client([_hanging_chunks(), _chunks("ok")])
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
    assert not state.get("vision_fallback_used")


@pytest.mark.asyncio
async def test_create_hang_times_out_and_falls_back(
    _vision_fallback, _fast_timeouts
):
    """The hang can strike inside create() itself, before any stream."""
    calls = []

    async def _create(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            await asyncio.Event().wait()
        return _chunks("quadrado vermelho")

    client = SimpleNamespace(
        chat=SimpleNamespace(
            completions=SimpleNamespace(create=AsyncMock(side_effect=_create))
        )
    )
    state = _vision_state()

    deltas = [
        delta
        async for delta, _acc, _calls in llm_stream(
            state, client=client, model=_PRIMARY_VISION
        )
    ]

    assert deltas == ["quadrado vermelho"]
    assert len(calls) == 2
    assert calls[1]["model"] == _FALLBACK_VISION


@pytest.mark.asyncio
async def test_stall_after_first_token_times_out_without_replay(
    _vision_fallback, _fast_timeouts
):
    async def _partial_then_hang():
        yield _chunk("par")
        await asyncio.Event().wait()

    client, create = _fake_client([_partial_then_hang()])
    state = _vision_state()

    seen = []
    with pytest.raises(ProviderTimeoutError, match="next chunk"):
        async for delta, _acc, _calls in llm_stream(
            state, client=client, model=_PRIMARY_VISION
        ):
            seen.append(delta)

    assert seen == ["par"]
    # A partial stream is never replayed, timeouts included.
    assert create.await_count == 1
    assert not state.get("vision_fallback_used")
