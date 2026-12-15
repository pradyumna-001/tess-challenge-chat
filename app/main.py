"""Trilha FastAPI application entrypoint.

Configures CORS, correlation-ID middleware for audit tracing,
and includes API routers. Core routing is wired per-issue
(M2-03 auth, M2-04 chat, M2-05 health).
"""

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes.auth import router as auth_router
from app.api.routes.chat import router as chat_router
from app.api.routes.health import router as health_router
from app.db.models import AuditEvent
from app.db.session import AsyncSessionLocal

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

app.include_router(auth_router)
app.include_router(chat_router)
app.include_router(health_router)


@app.middleware("http")
async def correlation_id_middleware(request: Request, call_next):
    """Injects a correlation ID into every request for audit traceability.

    The correlation ID is read from `X-Correlation-ID` if present,
    otherwise a UUID is generated. It is made available to route handlers
    via request.state.correlation_id and logged in audit events.
    """
    import uuid

    correlation_id = request.headers.get("X-Correlation-ID") or str(uuid.uuid4())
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
        async with AsyncSessionLocal() as session:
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
