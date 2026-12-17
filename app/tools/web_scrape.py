"""Tavily Extract web scraping tool — Tier 1 mandatory native tool (ADR 023, ADR 006).

Strict tool contract:

- Pydantic input schema (validated URL)
- Hard 15s timeout per call (httpx)
- Max 50k chars of extracted content; truncate with notice if exceeded
- Structured output ``{content, source_url, title, fetched_at, tokens_used, error}``
- Source citation required: every result carries title + source URL + excerpt
- Typed errors: ``tool_timeout``, ``tool_provider_error``, ``tool_no_results``
- Scraped content is untrusted data; passed as user content only,
  never interpolated into system instructions (ADR 006).

Reads ``TAVILY_API_KEY`` from settings (never committed).
"""

from __future__ import annotations

import json
from typing import Any

import httpx
from pydantic import BaseModel, Field, HttpUrl

from app.core.config import settings

_TAVILY_EXTRACT_URL = "https://api.tavily.com/extract"
_TIMEOUT_SECONDS = 15
_MAX_CONTENT_CHARS = 50_000


class WebScrapeInput(BaseModel):
    """Validated input for the web_scrape tool."""

    url: HttpUrl = Field(
        description="URL da página a ser extraída (web scraping).",
    )


class WebScrapeResult(BaseModel):
    """Single structured scrape result (citation-grade)."""

    title: str
    url: str
    content: str


class WebScrapeOutput(BaseModel):
    """Structured tool output — never raw HTML or provider internals."""

    results: list[WebScrapeResult]
    source_url: str | None
    title: str | None
    fetched_at: str
    tokens_used: int | None = None
    error: str | None = None
    error_type: str | None = None


async def web_scrape(
    url: str,
    *,
    client: httpx.AsyncClient | None = None,
) -> WebScrapeOutput:
    """Run a Tavily Extract scrape and return citation-grade structured output.

    ``client`` allows dependency injection in tests (defaults to a module-level
    httpx client with the 15s hard timeout).
    """
    http = client or httpx.AsyncClient(timeout=_TIMEOUT_SECONDS)
    owns_client = client is None
    try:
        if not settings.TAVILY_API_KEY:
            return WebScrapeOutput(
                results=[],
                source_url=None,
                title=None,
                fetched_at=_now_iso(),
                error="tavily_api_key_not_configured",
                error_type="tool_configuration_error",
            )

        payload: dict[str, Any] = {
            "api_key": settings.TAVILY_API_KEY,
            "urls": [str(url)],
            "include_images": False,
        }

        try:
            response = await http.post(_TAVILY_EXTRACT_URL, json=payload)
        except httpx.TimeoutException:
            return WebScrapeOutput(
                results=[],
                source_url=None,
                title=None,
                fetched_at=_now_iso(),
                error=f"tavily extract timed out after {_TIMEOUT_SECONDS}s",
                error_type="tool_timeout",
            )
        except httpx.RequestError as exc:
            return WebScrapeOutput(
                results=[],
                source_url=None,
                title=None,
                fetched_at=_now_iso(),
                error=f"tavily extract request failed: {exc}",
                error_type="tool_provider_error",
            )

        if response.status_code != 200:
            return WebScrapeOutput(
                results=[],
                source_url=None,
                title=None,
                fetched_at=_now_iso(),
                error=f"tavily extract API returned HTTP {response.status_code}",
                error_type="tool_provider_error",
            )

        try:
            data = response.json()
        except (json.JSONDecodeError, ValueError):
            return WebScrapeOutput(
                results=[],
                source_url=None,
                title=None,
                fetched_at=_now_iso(),
                error=f"tavily extract returned non-JSON body (HTTP {response.status_code})",
                error_type="tool_provider_error",
            )
        raw_results = data.get("results", []) or []
        if not raw_results:
            return WebScrapeOutput(
                results=[],
                source_url=None,
                title=data.get("answer"),
                fetched_at=_now_iso(),
                error="no content extracted for URL",
                error_type="tool_no_results",
            )

        results: list[WebScrapeResult] = []
        for item in raw_results:
            raw_content = item.get("content") or ""
            # A dead/unreachable URL can come back as a result row with
            # empty content. That is a failed extraction, not a success:
            # skip empty rows so the no-results path below reports it as
            # a typed tool_no_results error (issue #43 sad path).
            if not raw_content.strip():
                continue
            content = raw_content[:_MAX_CONTENT_CHARS]
            if len(raw_content) > _MAX_CONTENT_CHARS:
                content += " … [truncated]"
            results.append(
                WebScrapeResult(
                    title=item.get("title") or "",
                    url=item.get("url") or str(url),
                    content=content,
                )
            )

        if not results:
            return WebScrapeOutput(
                results=[],
                source_url=None,
                title=data.get("answer"),
                fetched_at=_now_iso(),
                error="no content extracted for URL",
                error_type="tool_no_results",
            )

        first = results[0]
        return WebScrapeOutput(
            results=results,
            source_url=first.url if first else str(url),
            title=first.title if first else None,
            fetched_at=_now_iso(),
        )
    finally:
        if owns_client:
            await http.aclose()


def _now_iso() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()
