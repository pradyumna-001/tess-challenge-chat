from types import SimpleNamespace
from typing import Any, AsyncGenerator, cast

import pytest
from openai import AsyncOpenAI

from app.graph import nodes
from app.graph.nodes import llm_reason, llm_stream
from app.graph.state import AgentState


class _FakeChunkStream:
    def __init__(self, chunks: list[Any]):
        self.chunks = chunks

    def __aiter__(self) -> AsyncGenerator[Any, None]:
        async def iterate():
            for chunk in self.chunks:
                yield chunk

        return iterate()


class _FakeCompletions:
    def __init__(self, chunks: list[Any]):
        self.chunks = chunks
        self.request: dict[str, Any] | None = None

    async def create(self, **request: Any):
        self.request = request
        return _FakeChunkStream(self.chunks)


@pytest.mark.asyncio
async def test_llm_stream_handles_usage_only_final_chunk_and_preserves_text(
    monkeypatch,
):
    chunks = [
        SimpleNamespace(
            choices=[SimpleNamespace(delta=SimpleNamespace(content=None))],
            usage=None,
        ),
        SimpleNamespace(
            choices=[SimpleNamespace(delta=SimpleNamespace(content="A capital "))],
            usage=None,
        ),
        SimpleNamespace(
            choices=[SimpleNamespace(delta=SimpleNamespace(content="is Brasilia."))],
            usage=None,
        ),
        SimpleNamespace(
            choices=[],
            usage=SimpleNamespace(total_tokens=42),
        ),
    ]
    completions = _FakeCompletions(chunks)
    client = cast(
        AsyncOpenAI,
        SimpleNamespace(
            chat=SimpleNamespace(completions=completions),
        ),
    )
    state: AgentState = {
        "messages": [{"role": "user", "content": "What is Brazil's capital?"}],
    }

    streamed = [item async for item in llm_stream(state, client=client)]

    assert streamed == [
        ("A capital ", "A capital ", []),
        ("is Brasilia.", "A capital is Brasilia.", []),
    ]
    assert state["tokens_used"] == 42
    assert completions.request is not None
    assert completions.request["stream_options"] == {"include_usage": True}

    monkeypatch.setattr(nodes, "_client", client)
    reasoned_state = await llm_reason(
        {"messages": [{"role": "user", "content": "What is Brazil's capital?"}]}
    )
    assert reasoned_state["response"] == "A capital is Brasilia."
    assert reasoned_state["tokens_used"] == 42
