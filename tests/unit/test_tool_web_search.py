"""Unit tests for the Tavily web_search tool (M3-01).

Mocks the httpx client so no network is required. Proves:

- search returns title, URL, snippet (citation-grade)
- structured output shape
- timeout → typed error `tool_timeout`, chat can continue
- provider error → typed error `tool_provider_error`
- no results → typed error `tool_no_results`
- missing API key → typed configuration error
"""

from types import SimpleNamespace
from typing import Any, AsyncGenerator

import httpx
import pytest

from app.tools.web_search import WebSearchInput, web_search
from app.core.config import settings
from pydantic import ValidationError


@pytest.fixture(autouse=True)
def _dummy_tavily_key():
    """Ensure TAVILY_API_KEY is set for tests that exercise the happy path.

    The missing-key case is explicitly tested in
    test_web_search_missing_api_key_configuration_error, which overrides this.
    """
    original = settings.TAVILY_API_KEY
    settings.TAVILY_API_KEY = "dummy-key-for-testing"
    try:
        yield
    finally:
        settings.TAVILY_API_KEY = original


class _FakeResponse:
    def __init__(self, status_code: int, json_data: dict[str, Any]):
        self.status_code = status_code
        self._json = json_data

    def json(self) -> dict[str, Any]:
        return self._json


class _FakeClient:
    """Fake httpx.AsyncClient capturing the request and returning a canned response."""

    def __init__(self, response: _FakeResponse, exc: Exception | None = None):
        self.response = response
        self.exc = exc
        self.sent: dict[str, Any] | None = None

    async def post(self, url: str, **kwargs: Any) -> _FakeResponse:
        self.sent = kwargs
        if self.exc is not None:
            raise self.exc
        return self.response

    async def aclose(self) -> None:
        return None


def _make_client(payload: dict[str, Any]) -> _FakeClient:
    return _FakeClient(_FakeResponse(200, payload))


@pytest.mark.asyncio
async def test_web_search_returns_title_url_snippet():
    """Search returns citation-grade results: title, URL, snippet."""
    client = _make_client(
        {
            "results": [
                {
                    "title": "Brasília - Wikipedia",
                    "url": "https://example.com/brasilia",
                    "content": "Brasília is the capital of Brazil.",
                    "score": 0.95,
                },
                {
                    "title": "Brazil facts",
                    "url": "https://example.com/brazil-facts",
                    "content": "Brazil is the largest country in South America.",
                    "score": 0.8,
                },
            ]
        }
    )
    output = await web_search("capital of Brazil", max_results=5, client=client)

    assert output.error is None
    assert len(output.results) == 2
    assert output.results[0].title == "Brasília - Wikipedia"
    assert output.results[0].url == "https://example.com/brasilia"
    assert "Brasília is the capital of Brazil." in output.results[0].content
    assert output.source_url == "https://example.com/brasilia"
    assert output.title == "Brasília - Wikipedia"
    assert output.fetched_at is not None

    # Request sent to Tavily with the validated schema.
    assert client.sent is not None
    assert client.sent["json"]["query"] == "capital of Brazil"
    assert client.sent["json"]["max_results"] == 5
    assert "api_key" in client.sent["json"]


@pytest.mark.asyncio
async def test_web_search_truncates_oversized_content():
    """Content beyond 50k chars is truncated with a notice."""
    long_content = "x" * 60_000
    client = _make_client(
        {"results": [{"title": "Big page", "url": "https://example.com/big", "content": long_content}]}
    )
    output = await web_search("big page", max_results=1, client=client)

    assert output.error is None
    assert len(output.results[0].content) <= 50_000 + len(" … [truncated]")
    assert output.results[0].content.endswith(" … [truncated]")


@pytest.mark.asyncio
async def test_web_search_timeout_typed_error():
    """Tavily timeout → typed error `tool_timeout`, no exception raised."""
    client = _FakeClient(_FakeResponse(200, {}), exc=httpx.TimeoutException("read timeout"))
    output = await web_search("query", max_results=5, client=client)

    assert output.error is not None
    assert output.error_type == "tool_timeout"
    assert output.results == []
    assert "timed out" in output.error


@pytest.mark.asyncio
async def test_web_search_provider_error_typed_error():
    """Non-200 / network error → typed error `tool_provider_error`."""
    client = _FakeClient(_FakeResponse(502, {}))
    output = await web_search("query", max_results=5, client=client)

    assert output.error is not None
    assert output.error_type == "tool_provider_error"
    assert "HTTP 502" in output.error


@pytest.mark.asyncio
async def test_web_search_no_results_typed_error():
    """Empty results → typed error `tool_no_results`."""
    client = _make_client({"results": []})
    output = await web_search("query", max_results=5, client=client)

    assert output.error is not None
    assert output.error_type == "tool_no_results"
    assert output.results == []


@pytest.mark.asyncio
async def test_web_search_missing_api_key_configuration_error():
    """No TAVILY_API_KEY → typed configuration error, graceful."""
    from app.core.config import settings

    original = settings.TAVILY_API_KEY
    settings.TAVILY_API_KEY = None
    try:
        client = _make_client({"results": []})
        output = await web_search("query", max_results=5, client=client)
        assert output.error is not None
        assert output.error_type == "tool_configuration_error"
        assert output.results == []
    finally:
        settings.TAVILY_API_KEY = original


@pytest.mark.asyncio
async def test_web_search_input_schema_validation():
    """Pydantic schema rejects empty query and clamps max_results."""
    with pytest.raises(ValidationError):
        WebSearchInput(query="", max_results=5)

    # max_results clamped to 1..10
    valid = WebSearchInput(query="q", max_results=5)
    assert valid.query == "q"
    assert valid.max_results == 5

    with pytest.raises(ValidationError):
        WebSearchInput(query="q", max_results=0)
    with pytest.raises(ValidationError):
        WebSearchInput(query="q", max_results=11)


@pytest.mark.asyncio
async def test_web_search_invalid_json_is_provider_error():
    """A 200 with a non-JSON body is a typed provider error, not a crash."""

    class _BadJsonResponse(_FakeResponse):
        def json(self):
            raise ValueError("not json")

    client = _FakeClient(_BadJsonResponse(200, {}))
    output = await web_search("query", max_results=5, client=client)

    assert output.error_type == "tool_provider_error"
    assert "invalid JSON" in (output.error or "")


@pytest.mark.asyncio
async def test_web_search_total_content_cap_across_results():
    """The 50k cap applies to the whole response, not per result."""
    client = _make_client(
        {
            "results": [
                {"title": "A", "url": "https://example.com/a", "content": "a" * 40_000},
                {"title": "B", "url": "https://example.com/b", "content": "b" * 40_000},
            ]
        }
    )
    output = await web_search("query", max_results=5, client=client)

    total = sum(len(r.content) for r in output.results)
    assert total <= 50_000 + len(" … [truncated]")
    assert output.results[1].content.endswith(" … [truncated]")


@pytest.mark.asyncio
async def test_web_search_skips_results_without_url():
    """Citation-grade output requires a URL; URL-less results are dropped."""
    client = _make_client(
        {"results": [{"title": "No URL", "url": "", "content": "orphan"}]}
    )
    output = await web_search("query", max_results=5, client=client)

    assert output.error_type == "tool_no_results"
    assert output.results == []
