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
    requested_url = str(url)
    http = client or httpx.AsyncClient(timeout=_TIMEOUT_SECONDS)
    owns_client = client is None
    try:
        if not settings.TAVILY_API_KEY:
            return WebScrapeOutput(
                results=[],
                source_url=requested_url,
                title=None,
                fetched_at=_now_iso(),
                error="tavily_api_key_not_configured",
                error_type="tool_configuration_error",
            )

        payload: dict[str, Any] = {
            "api_key": settings.TAVILY_API_KEY,
            "urls": [str(url)],
            "include_images": False,
            # Tavily Extract returns page text in ``raw_content`` (not
            # ``content``); markdown keeps headings available for the
            # citation title derivation below.
            "extract_depth": "basic",
            "format": "markdown",
        }

        try:
            response = await http.post(_TAVILY_EXTRACT_URL, json=payload)
        except httpx.TimeoutException:
            return WebScrapeOutput(
                results=[],
                source_url=requested_url,
                title=None,
                fetched_at=_now_iso(),
                error=f"tavily extract timed out after {_TIMEOUT_SECONDS}s",
                error_type="tool_timeout",
            )
        except httpx.RequestError as exc:
            return WebScrapeOutput(
                results=[],
                source_url=requested_url,
                title=None,
                fetched_at=_now_iso(),
                error=f"tavily extract request failed: {exc}",
                error_type="tool_provider_error",
            )

        if response.status_code != 200:
            return WebScrapeOutput(
                results=[],
                source_url=requested_url,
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
                source_url=requested_url,
                title=None,
                fetched_at=_now_iso(),
                error=f"tavily extract returned non-JSON body (HTTP {response.status_code})",
                error_type="tool_provider_error",
            )
        # Defensive parsing (issue #7, same standard as web_search #6):
        # the provider payload is untrusted shape-wise — a non-dict
        # body, non-list results, or non-dict rows must degrade to a
        # typed error, never raise into the chat turn.
        if not isinstance(data, dict):
            return WebScrapeOutput(
                results=[],
                source_url=requested_url,
                title=None,
                fetched_at=_now_iso(),
                error="tavily extract returned an unexpected payload",
                error_type="tool_provider_error",
            )
        raw_results = data.get("results", []) or []
        if not isinstance(raw_results, list):
            raw_results = []

        results: list[WebScrapeResult] = []
        remaining_chars = _MAX_CONTENT_CHARS
        for item in raw_results:
            if not isinstance(item, dict):
                continue
            raw_content = _extracted_text(item)
            # A dead/unreachable URL can come back as a result row with
            # empty content. That is a failed extraction, not a success:
            # skip empty rows so the no-results path below reports it as
            # a typed tool_no_results error (issue #43 sad path).
            if not raw_content.strip():
                continue
            if remaining_chars <= 0:
                break
            content = raw_content[:remaining_chars]
            if len(raw_content) > remaining_chars:
                content += " … [truncated]"
            remaining_chars = max(0, remaining_chars - len(raw_content))
            result_url = str(item.get("url") or "").strip() or requested_url
            results.append(
                WebScrapeResult(
                    title=(
                        str(item.get("title") or "").strip()
                        or _title_from_markdown(raw_content)
                        or result_url
                    ),
                    url=result_url,
                    content=content,
                )
            )

        if not results:
            # Tavily Extract reports per-URL failures in failed_results;
            # surface the provider's reason (bounded) so the degraded
            # answer can say *why* the page could not be read.
            reason = _failed_results_reason(data.get("failed_results"))
            error = "no content extracted for URL"
            if reason:
                error = f"{error}: {reason}"
            return WebScrapeOutput(
                results=[],
                source_url=requested_url,
                title=None,
                fetched_at=_now_iso(),
                error=error,
                error_type="tool_no_results",
            )

        first = results[0]
        return WebScrapeOutput(
            results=results,
            source_url=first.url,
            title=first.title,
            fetched_at=_now_iso(),
        )
    finally:
        if owns_client:
            await http.aclose()


def _extracted_text(item: dict[str, Any]) -> str:
    """Extracted page text from a Tavily Extract result row.

    Tavily Extract names the field ``raw_content``; ``content`` is kept
    as a defensive fallback for provider/test payload variants. Reading
    only ``content`` made every live extraction look empty (issue #7
    live proofs, 19/12/2026).
    """
    value = item.get("raw_content")
    if not (isinstance(value, str) and value.strip()):
        value = item.get("content")
    if value is None:
        return ""
    return value if isinstance(value, str) else str(value)


def _title_from_markdown(content: str) -> str:
    """Citation title from the first markdown heading, when present.

    Tavily Extract rows carry no ``title``; the page H1/H2 is the
    closest citation-grade title. Body text is never promoted to a
    title: without a heading the caller falls back to the URL.
    """
    checked = 0
    for line in content.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        checked += 1
        if checked > 12:
            break
        if stripped.startswith("#"):
            title = stripped.lstrip("#").strip().strip("*_` ").strip()
            if title:
                return title[:160]
    return ""


def _failed_results_reason(failed_results: Any) -> str:
    """Bounded provider reason from Tavily's ``failed_results`` rows."""
    if not isinstance(failed_results, list):
        return ""
    for item in failed_results:
        if not isinstance(item, dict):
            continue
        reason = str(item.get("error") or "").strip()
        if reason:
            return reason[:200]
    return ""


def _now_iso() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()
