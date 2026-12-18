"""Unit tests for tool_execute routing (M3-03).

Proves that tool_execute routes tool calls through the single
``_TOOL_NAME_TO_FN`` registry — calculator and datetime_now are reachable
through the real tool-calling flow, not unreachable dead code.
"""

import pytest

from app.graph.nodes import tool_execute


def _state_with_tool_call(tool_name: str, arguments: str) -> dict:
    return {
        "tool_calls": [
            {
                "id": "call_test_1",
                "function": {"name": tool_name, "arguments": arguments},
            }
        ],
    }


@pytest.mark.asyncio
async def test_tool_execute_routes_calculator_through_registry():
    """calculator tool call is dispatched via _TOOL_NAME_TO_FN registry."""
    state = _state_with_tool_call("calculator", '{"expression": "2 + 3 * 4"}')
    result = await tool_execute(state)

    tool_results = result.get("tool_results") or []
    assert len(tool_results) == 1
    tr = tool_results[0]
    assert tr["tool_name"] == "calculator"
    assert tr["error"] is None
    assert tr["content"] == "14"
    assert tr["source_url"] is None
    assert tr["title"] is None


@pytest.mark.asyncio
async def test_tool_execute_routes_datetime_now_through_registry():
    """datetime_now tool call is dispatched via _TOOL_NAME_TO_FN registry."""
    state = _state_with_tool_call("datetime_now", '{"timezone": "America/Sao_Paulo"}')
    result = await tool_execute(state)

    tool_results = result.get("tool_results") or []
    assert len(tool_results) == 1
    tr = tool_results[0]
    assert tr["tool_name"] == "datetime_now"
    assert tr["error"] is None
    assert "Current time (America/Sao_Paulo):" in tr["content"]


@pytest.mark.asyncio
async def test_tool_execute_unknown_tool_returns_not_available():
    """Unknown tool name returns tool_not_available via registry fallback."""
    state = _state_with_tool_call("nonexistent_tool", "{}")
    result = await tool_execute(state)

    tool_results = result.get("tool_results") or []
    assert len(tool_results) == 1
    tr = tool_results[0]
    assert tr["tool_name"] == "nonexistent_tool"
    assert tr["error"] == "tool_not_available"
    assert tr["error_type"] == "tool_not_available"
    assert tr["content"] == "tool 'nonexistent_tool' not available in this build"


@pytest.mark.asyncio
async def test_tool_execute_calculator_invalid_expression_typed_error():
    """calculator invalid expression returns typed error, never raises."""
    state = _state_with_tool_call("calculator", '{"expression": "1 / 0"}')
    result = await tool_execute(state)

    tool_results = result.get("tool_results") or []
    assert len(tool_results) == 1
    tr = tool_results[0]
    assert tr["tool_name"] == "calculator"
    assert tr["error"] is not None
    assert tr["error_type"] == "tool_calculation_error"
    assert tr["content"] == ""


@pytest.mark.asyncio
async def test_tool_execute_web_search_invalid_max_results_typed_error():
    """Model-supplied max_results is validated; garbage never raises."""
    state = _state_with_tool_call(
        "web_search", '{"query": "selic", "max_results": "abc"}'
    )
    result = await tool_execute(state)

    tr = result["tool_results"][0]
    assert tr["error_type"] == "tool_invalid_input"
    assert tr["content"] == ""


@pytest.mark.asyncio
async def test_tool_execute_web_search_returns_sources(monkeypatch):
    """web_search results carry structured sources for citation footers."""
    import app.graph.nodes as nodes_mod
    from app.tools.web_search import WebSearchOutput, WebSearchResult

    async def _fake_search(query, max_results=5, client=None):
        return WebSearchOutput(
            results=[
                WebSearchResult(
                    title="Fonte",
                    url="https://example.com/fonte",
                    content="trecho",
                )
            ],
            source_url="https://example.com/fonte",
            title="Fonte",
            fetched_at="2026-12-18T00:00:00+00:00",
        )

    monkeypatch.setattr(nodes_mod, "_web_search_fn", _fake_search)
    state = _state_with_tool_call("web_search", '{"query": "selic"}')
    result = await tool_execute(state)

    tr = result["tool_results"][0]
    assert tr["error"] is None
    assert tr["sources"] == [{"title": "Fonte", "url": "https://example.com/fonte"}]
    assert "https://example.com/fonte" in tr["content"]
