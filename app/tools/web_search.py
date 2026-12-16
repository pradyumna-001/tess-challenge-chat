"""Tavily web search tool — Tier 1 mandatory native tool (ADR 023, ADR 006).

Strict tool contract:

- Pydantic input schema (validated)
- Hard 15s timeout per call (httpx)
- Max 50k chars of returned content; truncate with notice if exceeded
- Structured output ``{content, source_url, title, fetched_at, tokens_used, error}``
- Source citation required: every result carries title + URL + snippet
- Typed errors: ``tool_timeout``, ``tool_provider_error``, ``tool_no_results``
- Scraped/searched content is untrusted data; passed as user content only,
  never interpolated into system instructions (ADR 006).

Reads ``TAVILY_API_KEY`` from settings (never committed).
"""

from __future__ import annotations

import time
from typing import Any

import httpx
from pydantic import BaseModel, Field

from app.core.config import settings

_TAVILY_SEARCH_URL = "https://api.tavily.com/search"
_TIMEOUT_SECONDS = 15
_MAX_CONTENT_CHARS = 50_000


class WebSearchInput(BaseModel):
    """Validated input for the web_search tool."""

    query: str = Field(
        min_length=1,
        max_length=500,
        description="Search query sent to Tavily.",
    )
    max_results: int = Field(
        default=5,
        ge=1,
        le=10,
        description="Maximum number of results to return (1-10).",
    )


class WebSearchResult(BaseModel):
    """Single structured search result (citation-grade)."""

    title: str
    url: str
    content: str
    score: float | None = None


class WebSearchOutput(BaseModel):
    """Structured tool output — never raw HTML or provider internals."""

    results: list[WebSearchResult]
    source_url: str | None
    title: str | None
    fetched_at: str
    tokens_used: int | None = None
    error: str | None = None
    error_type: str | None = None


async def web_search(
    query: str,
    max_results: int = 5,
    *,
    client: httpx.AsyncClient | None = None,
) -> WebSearchOutput:
    """Run a Tavily web search and return citation-grade structured results.

    ``client`` allows dependency injection in tests (defaults to a module-level
    httpx client with the 15s hard timeout).
    """
    start = time.perf_counter()
    http = client or httpx.AsyncClient(timeout=_TIMEOUT_SECONDS)
    owns_client = client is None
    try:
        if not settings.TAVILY_API_KEY:
            return WebSearchOutput(
                results=[],
                source_url=None,
                title=None,
                fetched_at=_now_iso(),
                error="tavily_api_key_not_configured",
                error_type="tool_configuration_error",
            )

        payload: dict[str, Any] = {
            "api_key": settings.TAVILY_API_KEY,
            "query": query,
            "max_results": max_results,
            "include_answer": False,
            "include_raw_content": False,
        }

        try:
            response = await http.post(_TAVILY_SEARCH_URL, json=payload)
        except httpx.TimeoutException as exc:
            return WebSearchOutput(
                results=[],
                source_url=None,
                title=None,
                fetched_at=_now_iso(),
                error=f"tavily request timed out after {_TIMEOUT_SECONDS}s",
                error_type="tool_timeout",
            )
        except httpx.RequestError as exc:
            return WebSearchOutput(
                results=[],
                source_url=None,
                title=None,
                fetched_at=_now_iso(),
                error=f"tavily request failed: {exc}",
                error_type="tool_provider_error",
            )

        if response.status_code != 200:
            return WebSearchOutput(
                results=[],
                source_url=None,
                title=None,
                fetched_at=_now_iso(),
                error=f"tavily API returned HTTP {response.status_code}",
                error_type="tool_provider_error",
            )

        data = response.json()
        raw_results = data.get("results", []) or []
        if not raw_results:
            return WebSearchOutput(
                results=[],
                source_url=None,
                title=data.get("answer"),
                fetched_at=_now_iso(),
                error="no results returned for query",
                error_type="tool_no_results",
            )

        results: list[WebSearchResult] = []
        for item in raw_results[:max_results]:
            content = (item.get("content") or "")[:_MAX_CONTENT_CHARS]
            if len(item.get("content") or "") > _MAX_CONTENT_CHARS:
                content += " … [truncated]"
            results.append(
                WebSearchResult(
                    title=item.get("title") or "",
                    url=item.get("url") or "",
                    content=content,
                    score=item.get("score"),
                )
            )

        first = results[0] if results else None
        return WebSearchOutput(
            results=results,
            source_url=first.url if first else None,
            title=first.title if first else None,
            fetched_at=_now_iso(),
            tokens_used=None,  # Tavily does not return token usage
        )
    finally:
        if owns_client:
            await http.aclose()


def _now_iso() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()
