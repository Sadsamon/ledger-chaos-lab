from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import text

from ledger.api.auth import admin_client, current_client
from ledger.domain import transfers
from ledger.domain.idempotency import run_once
from ledger.domain.money import MAX_AMOUNT, convert

router = APIRouter()
QUOTE_TTL_SECONDS = 30
Currency = Field(pattern="^[A-Z]{3}$")
Amount = Field(strict=True, gt=0, le=MAX_AMOUNT)
Key = Header(alias="Idempotency-Key", min_length=8, max_length=128)


class NewAccount(BaseModel):
    currency: str = Currency


class Deposit(BaseModel):
    account_id: UUID
    amount: int = Amount


class Transfer(BaseModel):
    source_account_id: UUID
    dest_account_id: UUID
    amount: int = Amount


class Rate(BaseModel):
    base: str = Currency
    quote: str = Currency
    rate: Decimal = Field(gt=0, le=100000, max_digits=20, decimal_places=10)


class QuoteRequest(BaseModel):
    base: str = Currency
    quote: str = Currency
    amount: int = Amount


class FxTransfer(BaseModel):
    quote_id: UUID
    source_account_id: UUID
    dest_account_id: UUID


async def _exponents(conn, base: str, quote: str) -> tuple[int, int]:
    rows = await conn.execute(
        text("SELECT code, exponent FROM currencies WHERE code IN (:b, :q)"),
        {"b": base, "q": quote},
    )
    found = dict(rows.all())
    if base == quote or base not in found or quote not in found:
        raise HTTPException(422, "unsupported_currency_pair")
    return found[base], found[quote]


async def _execute(request, client, key, operation, body, work) -> JSONResponse:
    status, result = await run_once(
        request.app.state.engine, client.id, key, operation,
        body.model_dump(mode="json"), work,
    )
    return JSONResponse(result, status_code=status)


@router.post("/accounts", status_code=201)
async def create_account(body: NewAccount, request: Request, client=Depends(current_client)):
    async with request.app.state.engine.begin() as conn:
        account_id = (
            await conn.execute(
                text(
                    "INSERT INTO accounts (client_id, kind, currency) "
                    "SELECT :c, 'wallet', code FROM currencies WHERE code = :cur "
                    "RETURNING id"
                ),
                {"c": client.id, "cur": body.currency},
            )
        ).scalar()
    if account_id is None:
        raise HTTPException(422, "unsupported_currency")
    return {"id": account_id, "currency": body.currency, "balance": 0}


@router.get("/accounts/{account_id}")
async def get_account(account_id: UUID, request: Request, client=Depends(current_client)):
    async with request.app.state.engine.connect() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT id, currency, balance FROM accounts "
                    "WHERE id = :i AND client_id = :c"
                ),
                {"i": account_id, "c": client.id},
            )
        ).first()
    if row is None:
        raise HTTPException(404, "account_not_found")
    return dict(row._mapping)


@router.post("/deposits")
async def post_deposit(body: Deposit, request: Request, key: str = Key,
                       client=Depends(admin_client)):
    return await _execute(
        request, client, key, "deposit", body,
        lambda conn: transfers.deposit(conn, client.id, body.account_id, body.amount),
    )


@router.post("/transfers")
async def post_transfer(body: Transfer, request: Request, key: str = Key,
                        client=Depends(current_client)):
    return await _execute(
        request, client, key, "transfer", body,
        lambda conn: transfers.transfer(
            conn, client.id, body.source_account_id, body.dest_account_id, body.amount
        ),
    )


@router.post("/fx/rates", status_code=201)
async def set_rate(body: Rate, request: Request, client=Depends(admin_client)):
    async with request.app.state.engine.begin() as conn:
        await _exponents(conn, body.base, body.quote)
        await conn.execute(
            text("INSERT INTO fx_rates (base, quote, rate) VALUES (:b, :q, :r)"),
            {"b": body.base, "q": body.quote, "r": body.rate},
        )
    return {"status": "ok"}


@router.post("/fx/quotes", status_code=201)
async def create_quote(body: QuoteRequest, request: Request, client=Depends(current_client)):
    async with request.app.state.engine.begin() as conn:
        src_exp, dst_exp = await _exponents(conn, body.base, body.quote)
        rate = (
            await conn.execute(
                text(
                    "SELECT rate FROM fx_rates WHERE base = :b AND quote = :q "
                    "AND as_of > now() - interval '1 hour' "
                    "ORDER BY as_of DESC LIMIT 1"
                ),
                {"b": body.base, "q": body.quote},
            )
        ).scalar()
        if rate is None:
            raise HTTPException(503, "no_fresh_rate")
        dest = convert(body.amount, rate, src_exp, dst_exp)
        if not 0 < dest <= MAX_AMOUNT:
            raise HTTPException(422, "amount_out_of_range")
        row = (
            await conn.execute(
                text(
                    "INSERT INTO fx_quotes (client_id, base, quote, rate, "
                    "source_amount, dest_amount, expires_at) VALUES (:c, :b, :q, "
                    ":r, :s, :d, now() + make_interval(secs => :ttl)) "
                    "RETURNING id, source_amount, dest_amount, expires_at"
                ),
                {"c": client.id, "b": body.base, "q": body.quote, "r": rate,
                 "s": body.amount, "d": dest, "ttl": QUOTE_TTL_SECONDS},
            )
        ).one()
    return dict(row._mapping)


@router.post("/fx/transfers")
async def post_fx_transfer(body: FxTransfer, request: Request, key: str = Key,
                           client=Depends(current_client)):
    return await _execute(
        request, client, key, "fx", body,
        lambda conn: transfers.fx_transfer(
            conn, client.id, body.quote_id, body.source_account_id, body.dest_account_id
        ),
    )
