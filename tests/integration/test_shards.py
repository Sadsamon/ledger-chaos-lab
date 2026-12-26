import asyncio
import uuid

import httpx
from sqlalchemy import text

from ledger.api.main import app
from ledger.domain import transfers
from ledger.seed import create_client


def test_sharded_deposits_spread_and_still_reconcile(monkeypatch):
    monkeypatch.setattr(transfers, "_shard_count", lambda: 16)

    async def scenario():
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://t") as http:
                http.headers["X-API-Key"] = await create_client(app.state.engine, "t", "admin")
                account = (await http.post("/accounts", json={"currency": "EUR"})).json()["id"]
                body = {"account_id": account, "amount": 5}
                results = await asyncio.gather(*(
                    http.post("/deposits", json=body, headers={"Idempotency-Key": str(uuid.uuid4())})
                    for _ in range(60)
                ))
                assert {r.status_code for r in results} == {201}
                assert (await http.get(f"/accounts/{account}")).json()["balance"] == 300
            async with app.state.engine.connect() as conn:
                used = (await conn.execute(text(
                    "SELECT count(DISTINCT account_id) FROM ledger_entries e "
                    "JOIN transfers t ON t.id = e.transfer_id "
                    "WHERE t.dest_account_id = :a AND e.direction = 'debit'"
                ), {"a": account})).scalar_one()
                assert used > 1

    asyncio.run(scenario())
