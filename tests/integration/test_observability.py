import asyncio
import os
import uuid

import httpx
from redis.asyncio import Redis

from ledger.api import rate_limit
from ledger.api.main import app
from ledger.metrics import RATE_LIMIT_ERRORS


def test_rate_limit_blocks_after_limit():
    async def scenario():
        redis = Redis.from_url(os.environ["REDIS_URL"])
        client = uuid.uuid4()
        results = [(await rate_limit.check(redis, client, 3))[0] for _ in range(5)]
        await redis.aclose()
        assert results == [True, True, True, False, False]

    asyncio.run(scenario())


def test_rate_limiter_fails_open():
    async def scenario():
        dead = Redis.from_url("redis://127.0.0.1:1/0", socket_connect_timeout=0.2)
        before = RATE_LIMIT_ERRORS._value.get()
        allowed, _ = await rate_limit.check(dead, uuid.uuid4(), 1)
        assert allowed and RATE_LIMIT_ERRORS._value.get() == before + 1

    asyncio.run(scenario())


def test_metrics_and_request_id():
    async def scenario():
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://t") as http:
                health = await http.get("/health", headers={"X-Request-ID": "abc-123"})
                body = (await http.get("/metrics")).text
        assert health.headers["x-request-id"] == "abc-123"
        assert 'ledger_http_requests_total{method="GET",route="/health",status="200"}' in body
        assert "ledger_db_pool_size 10.0" in body

    asyncio.run(scenario())


def test_breaker_skips_redis_after_repeated_failures():
    class Broken:
        calls = 0

        def pipeline(self):
            Broken.calls += 1
            raise ConnectionError

    async def scenario():
        rate_limit.reset()
        for _ in range(10):
            allowed, _ = await rate_limit.check(Broken(), uuid.uuid4(), 1)
            assert allowed
        assert Broken.calls == rate_limit.FAILURES_TO_OPEN
        rate_limit.reset()

    asyncio.run(scenario())
