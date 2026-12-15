"""LangGraph agent nodes: ``llm_reason`` -> ``tool_execute`` -> ``respond``.

M2 (nucleus): text-only streaming chat. Tools (web_search, scrape, …) are
wired in M3, so ``tool_execute`` is a pass-through for now. The LLM is
NVIDIA NIM, reached through its OpenAI-compatible endpoint.
"""

from __future__ import annotations

import time
from typing import Any

from openai import AsyncOpenAI

from app.core.config import settings
from app.graph.state import AgentState

_client = AsyncOpenAI(
    api_key=settings.NVIDIA_API_KEY,
    base_url=settings.NVIDIA_BASE_URL,
)

_MODEL = settings.NVIDIA_MODEL


async def llm_reason(state: AgentState) -> AgentState:
    """Call the LLM with the conversation history and produce a response."""
    start = time.perf_counter()
    try:
        messages: list[dict[str, Any]] = [
            {"role": m.get("role", "user"), "content": m.get("content", "")}
            for m in state.get("messages", [])
        ]
        if state.get("user_message"):
            messages.append({"role": "user", "content": state["user_message"]})

        completion = await _client.chat.completions.create(
            model=_MODEL,
            messages=messages,
            stream=False,
            temperature=0.7,
        )

        choice = completion.choices[0]
        content = choice.message.content or ""
        usage = completion.usage

        return {
            **state,
            "response": content,
            "model": _MODEL,
            "tokens_used": getattr(usage, "total_tokens", None) if usage else None,
            "latency_ms": int((time.perf_counter() - start) * 1000),
            "next": "tool_execute" if choice.message.tool_calls else "respond",
            "error": None,
        }
    except Exception as exc:  # noqa: BLE001 — surface as a graph error event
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
