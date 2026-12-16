"""Break the provider, watch an event dead-letter, heal it, replay it."""
import asyncio
import os
import time
import uuid

import httpx
from sqlalchemy import create_engine, text

from ledger.config import get_settings
from ledger.db.engine import build_engine
from ledger.seed import create_client
from ledger.workers.settings import WorkerSettings

API = os.environ.get("API_URL", "http://api:8000")
worker = WorkerSettings()
PROVIDER = worker.provider_url
db = create_engine(worker.sync_database_url)


async def make_key() -> str:
    engine = build_engine(get_settings())
    key = await create_client(engine, "demo", "admin")
    await engine.dispose()
    return key


def wait(label: str, check, seconds: int = 150):
    print(label, flush=True)
    end = time.time() + seconds
    while time.time() < end:
        value = check()
        if value:
            return value
        time.sleep(1)
    raise SystemExit(f"timed out: {label} (are relay and worker running? try make up)")


def scalar(sql: str, **params):
    with db.connect() as conn:
        return conn.execute(text(sql), params).scalar()


def backlog_empty() -> bool:
    return scalar(
        "SELECT count(*) FROM outbox_events o WHERE NOT EXISTS "
        "(SELECT 1 FROM processed_events p WHERE p.event_id = o.id) AND NOT EXISTS "
        "(SELECT 1 FROM dead_letters d WHERE d.event_id = o.id AND d.replayed_at IS NULL)"
    ) == 0


def main() -> None:
    http = httpx.Client(base_url=API, headers={"X-API-Key": asyncio.run(make_key())})
    httpx.post(f"{PROVIDER}/mode", json={}).raise_for_status()
    wait("1. Draining old events...", backlog_empty)

    httpx.post(f"{PROVIDER}/mode", json={"fail_rate": 1}).raise_for_status()
    try:
        account = http.post("/accounts", json={"currency": "USD"}).json()["id"]
        transfer = http.post(
            "/deposits", json={"account_id": account, "amount": 500},
            headers={"Idempotency-Key": str(uuid.uuid4())},
        ).json()["transfer_id"]
        event = str(scalar("SELECT id FROM outbox_events WHERE aggregate_id = :t", t=transfer))

        def dead():
            rows = http.get("/admin/dead-letters").json()
            return next((r for r in rows if r["event_id"] == event), None)

        letter = wait("2. Provider is down. Waiting for 5 attempts...", dead)
        print(f"   dead-lettered after {letter['attempts']} attempts")
    finally:
        httpx.post(f"{PROVIDER}/mode", json={}).raise_for_status()

    http.post(f"/admin/dead-letters/{letter['id']}/replay").raise_for_status()
    wait("3. Provider healed, replaying...",
         lambda: scalar("SELECT status FROM transfers WHERE id = :t", t=transfer) == "settled")
    print("PASS: transfer settled after replay")


if __name__ == "__main__":
    main()
