"""Trilha agent tools — native core toolkit (ADR 023 Tier 1 + Tier 2).

Each tool exposes a strict contract:

- Pydantic input schema (validated)
- Structured output: ``{content, source_url, title, fetched_at, tokens_used, error}``
- Hard timeout per call
- Max response size with truncation notice
- Typed error, never raw HTML/proprietary data

Tool outputs are untrusted evidence — they enter the prompt only as user
content, never as system instructions (ADR 006 indirect prompt injection
defense).
"""

from app.tools.calculator import CalculatorInput, calculate
from app.tools.datetime_now import DatetimeNowInput, datetime_now
from app.tools.web_scrape import WebScrapeInput, web_scrape
from app.tools.web_search import WebSearchInput, web_search

__all__ = [
    "CalculatorInput",
    "calculate",
    "DatetimeNowInput",
    "datetime_now",
    "WebSearchInput",
    "web_search",
    "WebScrapeInput",
    "web_scrape",
]
