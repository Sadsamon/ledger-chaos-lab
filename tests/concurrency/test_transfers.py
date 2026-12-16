"""Real Postgres, real concurrency, through the HTTP layer (in process).

Rows stay in the dev database because the ledger is append-only.
"""
import asyncio
import uuid

import httpx
from sqlalchemy import text

from ledger.api.main import app
from ledger.seed import create_client


def run(scenario):
    async def wrapper():
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://t") as http:
                key = await create_client(app.state.engine, "test", "admin")
                http.headers["X-API-Key"] = key
                await scenario(http)

    asyncio.run(wrapper())


def idem(key=None):
    return {"Idempotency-Key": key or str(uuid.uuid4())}


async def wallet(http, currency="USD", funds=0):
    account = (await http.post("/accounts", json={"currency": currency})).json()["id"]
    if funds:
        r = await http.post("/deposits", json={"account_id": account, "amount": funds},
                            headers=idem())
        assert r.status_code == 201
    return account


async def balance(http, account):
    return (await http.get(f"/accounts/{account}")).json()["balance"]


def send(http, source, dest, amount, key=None):
    body = {"source_account_id": source, "dest_account_id": dest, "amount": amount}
    return http.post("/transfers", json=body, headers=idem(key))


def test_no_double_spend():
    async def scenario(http):
        a, b = await wallet(http, funds=100), await wallet(http)
        results = await asyncio.gather(*(send(http, a, b, 10) for _ in range(50)))
        codes = [r.status_code for r in results]
        assert (codes.count(201), codes.count(409)) == (10, 40)
        assert (await balance(http, a), await balance(http, b)) == (0, 100)

    run(scenario)


def test_same_key_moves_money_once():
    async def scenario(http):
        a, b = await wallet(http, funds=100), await wallet(http)
        key = str(uuid.uuid4())
        results = await asyncio.gather(*(send(http, a, b, 10, key) for _ in range(20)))
        assert {r.status_code for r in results} == {201}
        assert len({r.json()["transfer_id"] for r in results}) == 1
        assert await balance(http, a) == 90
        assert (await send(http, a, b, 11, key)).status_code == 422

    run(scenario)


def test_opposite_directions_do_not_deadlock():
    async def scenario(http):
        a, b = await wallet(http, funds=500), await wallet(http, funds=500)
        results = await asyncio.gather(
            *(send(http, *pair, 1) for _ in range(20) for pair in ((a, b), (b, a)))
        )
        assert {r.status_code for r in results} == {201}
        assert await balance(http, a) == 500

    run(scenario)


def test_quote_is_single_use_and_rounds_down():
    async def scenario(http):
        usd, jpy = await wallet(http, "USD", 1000), await wallet(http, "JPY")
        await http.post("/fx/rates", json={"base": "USD", "quote": "JPY", "rate": "150.55"})
        quote = (await http.post(
            "/fx/quotes", json={"base": "USD", "quote": "JPY", "amount": 333}
        )).json()
        assert quote["dest_amount"] == 501  # 3.33 USD * 150.55 = 501.33 JPY
        body = {"quote_id": quote["id"], "source_account_id": usd, "dest_account_id": jpy}
        results = await asyncio.gather(
            *(http.post("/fx/transfers", json=body, headers=idem()) for _ in range(10))
        )
        codes = [r.status_code for r in results]
        assert (codes.count(201), codes.count(409)) == (1, 9)
        assert (await balance(http, usd), await balance(http, jpy)) == (667, 501)

    run(scenario)


def test_balances_match_ledger():
    async def scenario(http):
        async with app.state.engine.connect() as conn:
            drift = (await conn.execute(text(
                "SELECT a.id FROM accounts a LEFT JOIN ledger_entries e "
                "ON e.account_id = a.id GROUP BY a.id HAVING a.balance <> "
                "COALESCE(SUM(CASE e.direction WHEN 'credit' THEN e.amount "
                "ELSE -e.amount END), 0)"
            ))).all()
        assert drift == []

    run(scenario)
