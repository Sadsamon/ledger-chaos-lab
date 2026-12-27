from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from ledger.config import Settings


def build_engine(settings: Settings) -> AsyncEngine:
    # No overflow: pool exhaustion should be visible, not hidden.
    return create_async_engine(
        settings.database_url,
        pool_size=settings.db_pool_size,
        max_overflow=0,
        pool_timeout=settings.db_pool_timeout,
        pool_pre_ping=True,
        isolation_level="READ COMMITTED",
        # Fail fast when the database is unreachable instead of waiting out asyncpg's 60 s.
        connect_args={"timeout": settings.db_connect_timeout},
    )
