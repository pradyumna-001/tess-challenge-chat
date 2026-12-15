"""Trilha FastAPI application entrypoint.

Configures CORS, correlation-ID middleware for audit tracing,
and includes API routers. Core routing is wired per-issue
(M2-03 auth, M2-04 chat, M2-05 health).
"""

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes.auth import router as auth_router
from app.api.routes.chat import router as chat_router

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


@app.get("/health", tags=["health"])
async def health():
    """Liveness probe. Deep dependency check is added in M2-05."""
    return {"status": "ok"}
