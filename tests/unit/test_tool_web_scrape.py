"""Unit tests for the Tavily web_scrape tool (M3-02).

Mocks the httpx client so no network is required. Proves:

- scrape returns title, URL, extracted content (citation-grade)
- structured output shape
- timeout → typed error `tool_timeout`
- provider error → typed error `tool_provider_error`
- no results → typed error `tool_no_results`
- missing API key → typed configuration error
"""

import json
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from app.core.config import settings
from app.tools.web_scrape import WebScrapeInput, web_scrape


@pytest.fixture(autouse=True)
def _dummy_tavily_key():
    """Ensure TAVILY_API_KEY is set for tests that exercise the happy path."""
    original = settings.TAVILY_API_KEY
    settings.TAVILY_API_KEY = "dummy-key-for-testing"
    try:
        yield
    finally:
        settings.TAVILY_API_KEY = original


class _FakeResponse:
    def __init__(
        self,
        status_code: int,
        json_data: dict[str, Any],
        json_error: Exception | None = None,
    ):
        self.status_code = status_code
        self._json = json_data
        self._json_error = json_error

    def json(self) -> dict[str, Any]:
        if self._json_error is not None:
            raise self._json_error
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
async def test_web_scrape_returns_title_url_content():
    """Scrape returns citation-grade result: title, URL, extracted content."""
    client = _make_client(
        {
            "results": [
                {
                    "title": "Brasília - Wikipedia",
                    "url": "https://example.com/brasilia",
                    "content": "Brasília is the capital of Brazil.",
                }
            ]
        }
    )
    output = await web_scrape("https://example.com/brasilia", client=client)

    assert output.error is None
    assert len(output.results) == 1
    assert output.results[0].title == "Brasília - Wikipedia"
    assert output.results[0].url == "https://example.com/brasilia"
    assert "Brasília is the capital of Brazil." in output.results[0].content
    assert output.source_url == "https://example.com/brasilia"
    assert output.title == "Brasília - Wikipedia"
    assert output.fetched_at is not None

    assert client.sent is not None
    assert client.sent["json"]["urls"] == ["https://example.com/brasilia"]
    assert "api_key" in client.sent["json"]


@pytest.mark.asyncio
async def test_web_scrape_truncates_oversized_content():
    """Content beyond 50k chars is truncated with a notice."""
    long_content = "x" * 60_000
    client = _make_client({"results": [{"title": "Big page", "url": "https://example.com/big", "content": long_content}]})
    output = await web_scrape("https://example.com/big", client=client)

    assert output.error is None
    assert len(output.results[0].content) <= 50_000 + len(" … [truncated]")
    assert output.results[0].content.endswith(" … [truncated]")


@pytest.mark.asyncio
async def test_web_scrape_timeout_typed_error():
    """Tavily Extract timeout → typed error `tool_timeout`, no exception raised."""
    client = _FakeClient(_FakeResponse(200, {}), exc=httpx.TimeoutException("read timeout"))
    output = await web_scrape("https://example.com/q", client=client)

    assert output.error is not None
    assert output.error_type == "tool_timeout"
    assert output.results == []
    assert "timed out" in output.error


@pytest.mark.asyncio
async def test_web_scrape_provider_error_typed_error():
    """Non-200 / network error → typed error `tool_provider_error`."""
    client = _FakeClient(_FakeResponse(502, {}))
    output = await web_scrape("https://example.com/q", client=client)

    assert output.error is not None
    assert output.error_type == "tool_provider_error"
    assert "HTTP 502" in output.error


@pytest.mark.parametrize(
    "parse_error",
    [
        json.JSONDecodeError("Expecting value", "<html>", 0),
        ValueError("invalid JSON"),
    ],
)
@pytest.mark.asyncio
async def test_web_scrape_non_json_success_response_is_typed_provider_error(
    parse_error,
):
    """HTTP 200 with a non-JSON body returns a typed error instead of raising."""
    client = _FakeClient(
        _FakeResponse(200, {}, json_error=parse_error),
    )

    output = await web_scrape("https://example.com/q", client=client)

    assert output.results == []
    assert output.source_url is None
    assert output.title is None
    assert output.fetched_at
    assert output.error == "tavily extract returned non-JSON body (HTTP 200)"
    assert output.error_type == "tool_provider_error"


@pytest.mark.asyncio
async def test_web_scrape_no_results_typed_error():
    """Empty results → typed error `tool_no_results`."""
    client = _make_client({"results": []})
    output = await web_scrape("https://example.com/q", client=client)

    assert output.error is not None
    assert output.error_type == "tool_no_results"
    assert output.results == []


@pytest.mark.asyncio
async def test_web_scrape_missing_api_key_configuration_error():
    """No TAVILY_API_KEY → typed configuration error, graceful."""
    original = settings.TAVILY_API_KEY
    settings.TAVILY_API_KEY = None
    try:
        client = _make_client({"results": []})
        output = await web_scrape("https://example.com/q", client=client)
        assert output.error is not None
        assert output.error_type == "tool_configuration_error"
        assert output.results == []
    finally:
        settings.TAVILY_API_KEY = original


@pytest.mark.asyncio
async def test_web_scrape_input_schema_validation():
    """Pydantic schema rejects empty/invalid URL."""
    with pytest.raises(ValidationError):
        WebScrapeInput(url="")

    valid = WebScrapeInput(url="https://example.com/page")
    assert str(valid.url) == "https://example.com/page"


@pytest.mark.asyncio
async def test_web_scrape_empty_content_result_is_no_results_error():
    """Dead URL shape: result row with empty content → typed tool_no_results.

    Tavily Extract can return a result entry whose content is empty for
    unreachable pages. That must surface as a failure (tool_call_failed
    upstream), never as a successful empty scrape (issue #43).
    """
    client = _make_client(
        {"results": [{"title": "", "url": "https://dead.example/x", "content": ""}]}
    )
    output = await web_scrape("https://dead.example/x", client=client)

    assert output.results == []
    assert output.error_type == "tool_no_results"
    assert output.error is not None


@pytest.mark.asyncio
async def test_web_scrape_skips_empty_rows_keeps_real_content():
    """Mixed payload: empty rows are dropped, real content still succeeds."""
    client = _make_client(
        {
            "results": [
                {"title": "", "url": "https://dead.example/x", "content": "  "},
                {
                    "title": "Real page",
                    "url": "https://example.com/real",
                    "content": "Extracted text.",
                },
            ]
        }
    )
    output = await web_scrape("https://example.com/real", client=client)

    assert output.error is None
    assert len(output.results) == 1
    assert output.results[0].title == "Real page"
    assert output.source_url == "https://example.com/real"
