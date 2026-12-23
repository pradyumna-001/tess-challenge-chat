"""Trilha FastAPI application entrypoint.

Configures CORS, correlation-ID middleware for audit tracing,
includes API routers, and serves the frontend SPA build in production
(single-container decision: ADR 026).

Core routing is wired per-issue (M2-03 auth, M2-04 chat, M2-05 health).
All API routes are prefixed with `/api/` so they do not collide with
frontend SPA routes served from `frontend/dist/`.
"""

import os

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.routes.auth import router as auth_router
from app.api.routes.chat import router as chat_router
from app.api.routes.connectors import router as connectors_router
from app.api.routes.conversations import router as conversations_router
from app.api.routes.credits import router as credits_router
from app.api.routes.health import router as health_router
from app.api.routes.mcp import router as mcp_router
from app.api.routes.mcp_example import router as mcp_example_router
from app.api.routes.memories import router as memories_router
from app.api.routes.shares import router as shares_router
from app.api.routes.uploads import router as uploads_router
from app.db.models import AuditEvent
from app.db.session import session_scope

app = FastAPI(title="Trilha", version="0.1.0")

# CORS — restrict to known origins in production; open for local dev/eval.
# allow_credentials=False until auth origins are defined (M2-03).
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# API routes under /api/ prefix so frontend SPA routes (/login, /chat/:id)
# can be served from the same origin without collision.
app.include_router(auth_router, prefix="/api")
app.include_router(chat_router, prefix="/api")
app.include_router(conversations_router, prefix="/api")
app.include_router(credits_router, prefix="/api")
app.include_router(health_router, prefix="/api")
app.include_router(mcp_router, prefix="/api")
# Bundled example MCP server (issue #45): loopback-only JSON-RPC
# endpoint the MCP client connects to by default.
app.include_router(mcp_example_router)
app.include_router(shares_router, prefix="/api")
app.include_router(uploads_router, prefix="/api")
app.include_router(memories_router, prefix="/api")
app.include_router(connectors_router, prefix="/api")

# Serve frontend static assets (JS/CSS from Vite build).
_STATIC_DIR = os.path.join(
    os.path.dirname(os.path.dirname(__file__)), "frontend", "dist"
)
if os.path.isdir(_STATIC_DIR):
    app.mount(
        "/assets",
        StaticFiles(directory=os.path.join(_STATIC_DIR, "assets")),
        name="static",
    )

    @app.get("/")
    async def _spa_root():
        return FileResponse(os.path.join(_STATIC_DIR, "index.html"))

    @app.get("/{full_path:path}")
    async def _spa_fallback(full_path: str):
        """SPA fallback: serve index.html for frontend routes, 404 for /api/*."""
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="not found")
        return FileResponse(os.path.join(_STATIC_DIR, "index.html"))


@app.middleware("http")
async def correlation_id_middleware(request: Request, call_next):
    """Injects a correlation ID into every request for audit traceability.

    The correlation ID is read from `X-Correlation-ID` if present,
    otherwise a UUID is generated. It is made available to route handlers
    via request.state.correlation_id and logged in audit events.
    """
    import uuid

    # Truncate to audit_events.correlation_id String(128) before any audit
    # insert uses it, so a long custom header cannot overflow the column.
    correlation_id = (request.headers.get("X-Correlation-ID") or str(uuid.uuid4()))[:128]
    request.state.correlation_id = correlation_id
    response = await call_next(request)
    response.headers["X-Correlation-ID"] = correlation_id
    return response


@app.on_event("startup")
async def _emit_deploy_health_checked() -> None:
    """Emit ``deploy_health_checked`` audit event on startup (ADR 030, ADR 014).

    Recorded once per deploy — not per /health request — so Docker
    HEALTHCHECK (every 30s) does not spam the append-only audit table.
    Best-effort: if the DB is not ready yet on first startup, the app
    still comes up (the event is retried implicitly on restart).
    """
    try:
        async with session_scope() as session:
            session.add(
                AuditEvent(
                    event_name="deploy_health_checked",
                    user_id=None,
                    conversation_id=None,
                    correlation_id="",
                    status="succeeded",
                )
            )
            await session.commit()
    except Exception:  # noqa: BLE001, S110 — startup audit must not block the app
        pass
