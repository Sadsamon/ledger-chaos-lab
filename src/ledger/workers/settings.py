from pydantic_settings import BaseSettings


class WorkerSettings(BaseSettings):
    database_url: str
    redis_url: str
    provider_url: str = "http://provider:9000"
    max_attempts: int = 5
    backoff_base: float = 2.0
    sweep_after_seconds: int = 60

    @property
    def sync_database_url(self) -> str:
        return self.database_url.replace("+asyncpg", "+psycopg")
