import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeout

from ledger.api.admin import router as admin_router
from ledger.api.observability import ObservabilityMiddleware
from ledger.api.routes import router
from ledger.config import get_settings
from ledger.db.engine import build_engine
from ledger.logging_config import configure_logging
from ledger.metrics import POOL_IN_USE, POOL_SIZE


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    settings = get_settings()
    app.state.engine = build_engine(settings)
    pool = app.state.engine.sync_engine.pool
    POOL_IN_USE.set_function(pool.checkedout)
    POOL_SIZE.set(settings.db_pool_size)
    app.state.redis = Redis.from_url(
        settings.redis_url, socket_timeout=1, socket_connect_timeout=1
    )
    yield
    await app.state.redis.aclose()
    await app.state.engine.dispose()


app = FastAPI(title="Ledger Engine", lifespan=lifespan)
app.add_middleware(ObservabilityMiddleware)
app.include_router(router)
app.include_router(admin_router)


async def database_unavailable(request: Request, exc: Exception) -> JSONResponse:
    """Postgres is unreachable: say so quickly. Clients retry with the same key."""
    return JSONResponse({"error": "database_unavailable"}, status_code=503,
                        headers={"Retry-After": "1"})


for _exc in (OperationalError, InterfaceError, OSError):
    app.add_exception_handler(_exc, database_unavailable)


@app.exception_handler(PoolTimeout)
async def pool_exhausted(request: Request, exc: PoolTimeout) -> JSONResponse:
    """Shed load clearly. The client retries with the same idempotency key."""
    return JSONResponse({"error": "busy"}, status_code=503, headers={"Retry-After": "1"})


@app.get("/metrics", include_in_schema=False)
async def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.get("/health")
async def health() -> dict:
    """Liveness: the process is running. Checks no dependencies."""
    return {"status": "ok"}


@app.get("/ready")
async def ready(request: Request, response: Response) -> dict:
    """Readiness: Postgres is required; Redis being down only degrades."""

    async def ping_db() -> None:
        async with request.app.state.engine.connect() as conn:
            await conn.execute(text("SELECT 1"))

    checks = {"postgres": "ok", "redis": "ok"}
    try:
        await asyncio.wait_for(ping_db(), timeout=2)
    except Exception:
        checks["postgres"] = "down"
        response.status_code = 503
    try:
        await request.app.state.redis.ping()
    except Exception:
        checks["redis"] = "down"
    return checks
