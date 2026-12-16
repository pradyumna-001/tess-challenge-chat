"""LangGraph agent nodes: ``llm_reason`` -> ``tool_execute`` -> ``respond``.

M2 (nucleus): text-only chat. ``llm_stream`` delivers **real token streaming**
(OpenAI-compatible ``stream=True``) so the client receives deltas as they arrive
rather than waiting for full generation. ``llm_reason`` consumes the same stream
and accumulates it for the graph / non-streaming path. Tools (web_search, scrape,
…) are wired in M3, so ``tool_execute`` is a pass-through for now. The LLM is
NVIDIA NIM, reached through its OpenAI-compatible endpoint.
"""

from __future__ import annotations

import time
from typing import Any, AsyncGenerator, Tuple

from openai import AsyncOpenAI

from app.core.config import settings
from app.graph.state import AgentState

_client = AsyncOpenAI(
    api_key=settings.NVIDIA_API_KEY,
    base_url=settings.NVIDIA_BASE_URL,
)

_MODEL = settings.NVIDIA_MODEL


async def _stream_completion(
    messages: list[dict[str, Any]],
    client: AsyncOpenAI,
) -> AsyncGenerator[Tuple[str | None, int | None], None]:
    """Yield text deltas and final token usage from NVIDIA NIM."""
    completion = await client.chat.completions.create(
        model=_MODEL,
        messages=messages,
        stream=True,
        stream_options={"include_usage": True},
        temperature=0.7,
    )
    async for chunk in completion:
        usage = chunk.usage
        total_tokens = usage.total_tokens if usage is not None else None
        if not chunk.choices:
            if total_tokens is not None:
                yield None, total_tokens
            continue

        delta = chunk.choices[0].delta.content or ""
        if delta or total_tokens is not None:
            yield delta or None, total_tokens


async def llm_stream(
    state: AgentState,
    client: AsyncOpenAI | None = None,
) -> AsyncGenerator[Tuple[str, str], None]:
    """Stream the LLM response token-by-token.

    Yields ``(delta, accumulated)`` pairs so the caller can emit each delta as
    an SSE ``token`` event in real time. ``accumulated`` after the last yield is
    the complete response, ready to persist.

    ``client`` allows dependency injection in tests (defaults to the module
    NVIDIA NIM client).
    """
    openai_client = client or _client
    messages: list[dict[str, Any]] = [
        {"role": m.get("role", "user"), "content": m.get("content", "")}
        for m in state.get("messages", [])
    ]
    if state.get("user_message"):
        messages.append({"role": "user", "content": state["user_message"]})

    accumulated = ""
    async for delta, tokens_used in _stream_completion(messages, openai_client):
        if tokens_used is not None:
            state["tokens_used"] = tokens_used
        if delta is None:
            continue
        accumulated += delta
        yield delta, accumulated


async def llm_reason(state: AgentState) -> AgentState:
    """Call the LLM and accumulate the full response (graph / non-stream path).

    Consumes ``llm_stream`` to completion and returns the assembled response,
    mirroring the streaming path so both code paths share the LLM call.
    """
    start = time.perf_counter()
    accumulated = ""
    try:
        async for _delta, accumulated in llm_stream(state):
            pass
        # Tool calls are not requested in M2 (no tools registered).
        return {
            **state,
            "response": accumulated,
            "model": _MODEL,
            "tokens_used": state.get("tokens_used"),
            "latency_ms": int((time.perf_counter() - start) * 1000),
            "next": "respond",
            "error": None,
        }
    except Exception as exc:  # surface as a graph error event
        return {
            **state,
            "error": f"llm_reason: {exc}",
            "next": "respond",
            "latency_ms": int((time.perf_counter() - start) * 1000),
        }


async def tool_execute(state: AgentState) -> AgentState:
    """Execute tool calls requested by the LLM.

    M2: no tools are registered yet (M3). Passes through so the graph still
    reaches ``respond``. When tools are added, this node runs each tool and
    appends ``tool_results``.
    """
    results = []
    for call in state.get("tool_calls") or []:
        results.append(
            {
                "tool_call_id": call.get("id"),
                "tool_name": (call.get("function") or {}).get("name", "unknown"),
                "content": "tool not available in M2",
                "error": "tool_not_available",
            }
        )
    return {
        **state,
        "tool_results": results,
        "next": "respond",
    }


async def respond(state: AgentState) -> AgentState:
    """Finalize the turn. The response is already in ``state["response"]``."""
    return state
