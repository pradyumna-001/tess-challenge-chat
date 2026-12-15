"""Deep health check endpoint (ADR 030).

Verifies PostgreSQL, Redis, NVIDIA NIM provider, and Tavily tool endpoint.
Returns 200 when all dependencies are ok, 503 when any is unhealthy.
Designed for the stranger test: public link must prove the service is alive.

External checks are timeout-bounded and do not consume LLM credits on every
call: NVIDIA uses `models.list()` (connectivity only, no tokens), Tavily checks
API-key presence (full tool reachability is validated in M3).
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from openai import AsyncOpenAI
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.session import get_db

router = APIRouter(tags=["health"])

_TIMEOUT_SECONDS = 5.0


async def _check_postgres(db: AsyncSession) -> dict[str, Any]:
    """SELECT 1 against PostgreSQL."""
    start = time.perf_counter()
    try:
        await asyncio.wait_for(db.execute(text("SELECT 1")), timeout=_TIMEOUT_SECONDS)
        return {"status": "ok", "latency_ms": int((time.perf_counter() - start) * 1000)}
    except Exception as exc:  # noqa: BLE001 — report any DB failure as unhealthy
        return {"status": "unhealthy", "error": type(exc).__name__, "latency_ms": int((time.perf_counter() - start) * 1000)}


async def _check_redis() -> dict[str, Any]:
    """PING against Redis."""
    start = time.perf_counter()
    client = Redis.from_url(settings.REDIS_URL, decode_responses=True, socket_timeout=_TIMEOUT_SECONDS)
    try:
        await asyncio.wait_for(client.ping(), timeout=_TIMEOUT_SECONDS)
        return {"status": "ok", "latency_ms": int((time.perf_counter() - start) * 1000)}
    except Exception as exc:  # noqa: BLE001
        return {"status": "unhealthy", "error": type(exc).__name__, "latency_ms": int((time.perf_counter() - start) * 1000)}
    finally:
        await client.close()


async def _check_nvidia() -> dict[str, Any]:
    """NVIDIA NIM reachability via models.list() — connectivity only, no tokens consumed."""
    start = time.perf_counter()
    client = AsyncOpenAI(api_key=settings.NVIDIA_API_KEY, base_url=settings.NVIDIA_BASE_URL)
    try:
        await asyncio.wait_for(client.models.list(), timeout=_TIMEOUT_SECONDS)
        return {"status": "ok", "latency_ms": int((time.perf_counter() - start) * 1000)}
    except Exception as exc:  # noqa: BLE001
        return {"status": "unhealthy", "error": type(exc).__name__, "latency_ms": int((time.perf_counter() - start) * 1000)}
    finally:
        await client.close()


async def _check_tavily() -> dict[str, Any]:
    """Tavily tool endpoint — API-key presence + lightweight connectivity.

    A full Tavily search would consume credits on every health check
    (Docker HEALTHCHECK runs every 30s), so we verify key presence and
    endpoint reachability without a search. Full tool reachability is
    validated separately in M3 (tools working).
    """
    start = time.perf_counter()
    if not settings.TAVILY_API_KEY or settings.TAVILY_API_KEY.startswith("your-"):
        return {"status": "unhealthy", "error": "TAVILY_API_KEY not configured", "latency_ms": int((time.perf_counter() - start) * 1000)}
    try:
        import urllib.request

        req = urllib.request.Request(
            "https://api.tavily.com",
            method="HEAD",
            headers={"User-Agent": "trilha-health-check"},
        )
        await asyncio.wait_for(
            asyncio.to_thread(urllib.request.urlopen, req, timeout=_TIMEOUT_SECONDS),
            timeout=_TIMEOUT_SECONDS,
        )
        return {"status": "ok", "latency_ms": int((time.perf_counter() - start) * 1000)}
    except Exception as exc:  # noqa: BLE001
        return {"status": "unhealthy", "error": type(exc).__name__, "latency_ms": int((time.perf_counter() - start) * 1000)}


_CHECKS = [
    ("db", _check_postgres),
    ("redis", _check_redis),
    ("llm", _check_nvidia),
    ("tools", _check_tavily),
]


@router.get("/health")
async def health(db: AsyncSession = Depends(get_db)):
    """Deep dependency health check.

    Response:
      200 — all dependencies ok
      503 — any dependency unhealthy/degraded

    Body: {"status": "ok"|"degraded"|"unhealthy", "dependencies": {...}, "latency_ms": int}
    """
    start = time.perf_counter()

    # DB check needs the session; others are independent.
    db_result = await _check_postgres(db)
    other_results = await asyncio.gather(
        _check_redis(),
        _check_nvidia(),
        _check_tavily(),
    )

    dependency_names = ["db", "redis", "llm", "tools"]
    all_results = [db_result] + list(other_results)
    dependencies = dict(zip(dependency_names, all_results))

    statuses = [dep["status"] for dep in dependencies.values()]
    if all(s == "ok" for s in statuses):
        overall = "ok"
        http_status = status.HTTP_200_OK
    else:
        overall = "degraded"
        http_status = status.HTTP_503_SERVICE_UNAVAILABLE

    return JSONResponse(
        status_code=http_status,
        content={
            "status": overall,
            "dependencies": dependencies,
            "latency_ms": int((time.perf_counter() - start) * 1000),
        },
    )
