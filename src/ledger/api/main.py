import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.exc import TimeoutError as PoolTimeout

from ledger.api.admin import router as admin_router
from ledger.api.routes import router
from ledger.config import get_settings
from ledger.db.engine import build_engine


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    app.state.engine = build_engine(settings)
    app.state.redis = Redis.from_url(
        settings.redis_url, socket_timeout=1, socket_connect_timeout=1
    )
    yield
    await app.state.redis.aclose()
    await app.state.engine.dispose()


app = FastAPI(title="Ledger Engine", lifespan=lifespan)
app.include_router(router)
app.include_router(admin_router)


@app.exception_handler(PoolTimeout)
async def pool_exhausted(request: Request, exc: PoolTimeout) -> JSONResponse:
    """Shed load clearly. The client retries with the same idempotency key."""
    return JSONResponse({"error": "busy"}, status_code=503, headers={"Retry-After": "1"})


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
