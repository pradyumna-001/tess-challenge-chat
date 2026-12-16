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


@pytest.mark.asyncio
async def test_llm_stream_includes_current_info_search_policy_without_forcing_tool():
    completions = _FakeCompletions([])
    client = cast(
        AsyncOpenAI,
        SimpleNamespace(
            chat=SimpleNamespace(completions=completions),
        ),
    )
    state: AgentState = {
        "messages": [
            {"role": "user", "content": "Qual é a taxa Selic atual?"},
        ],
    }

    streamed = [
        item
        async for item in llm_stream(state, client=client, tools=nodes.TOOLS)
    ]

    assert streamed == []
    assert completions.request is not None
    assert completions.request["tool_choice"] == "auto"
    messages = completions.request["messages"]
    assert messages[0]["role"] == "system"
    system_prompt = messages[0]["content"].lower()
    assert "web_search" in system_prompt
    assert "taxas" in system_prompt
    assert "título e url" in system_prompt
    assert "sem busca desnecessária" in system_prompt
    assert messages[-1] == {
        "role": "user",
        "content": "Qual é a taxa Selic atual?",
    }
    assert any(
        tool["function"]["name"] == "web_search"
        for tool in completions.request["tools"]
    )


@pytest.mark.asyncio
async def test_llm_stream_skips_search_policy_when_search_tool_is_unavailable():
    completions = _FakeCompletions([])
    client = cast(
        AsyncOpenAI,
        SimpleNamespace(
            chat=SimpleNamespace(completions=completions),
        ),
    )
    state: AgentState = {
        "messages": [
            {"role": "user", "content": "Qual foi o placar de ontem?"},
            {
                "role": "assistant",
                "tool_calls": [
                    {
                        "id": "call_search",
                        "type": "function",
                        "function": {
                            "name": "web_search",
                            "arguments": '{"query":"placar"}',
                        },
                    }
                ],
            },
            {
                "role": "tool",
                "tool_call_id": "call_search",
                "content": "- Jogo (https://example.com): Placar 2 a 1",
            },
        ],
    }

    async for _ in llm_stream(state, client=client):
        pass

    assert completions.request is not None
    assert "tools" not in completions.request
    assert completions.request["messages"][0]["role"] == "user"
    assert all(
        message["role"] != "system"
        for message in completions.request["messages"]
    )
    assert completions.request["messages"][2]["tool_call_id"] == "call_search"
