from functools import lru_cache

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: str
    redis_url: str
    db_pool_size: int = 10
    db_pool_timeout: float = 3.0
    db_connect_timeout: float = 2.0
    rate_limit_per_minute: int = 600
    rate_limit_breaker: bool = True
    system_account_shards: int = 1  # 1 = baseline; up to 16 are provisioned


@lru_cache
def get_settings() -> Settings:
    return Settings()
