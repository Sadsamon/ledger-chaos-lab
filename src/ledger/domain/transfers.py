import json
import random
import time

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from ledger.config import get_settings
from ledger.domain.errors import LedgerError
from ledger.metrics import LOCK_WAIT


async def _lock_accounts(conn: AsyncConnection, ids: list) -> dict:
    # One global lock order (by id) prevents deadlocks. NO KEY UPDATE still
    # serialises balance writers without blocking foreign-key checks.
    started = time.perf_counter()
    rows = await conn.execute(
        text(
            "SELECT id, client_id, kind, currency, balance FROM accounts "
            "WHERE id = ANY(:ids) ORDER BY id FOR NO KEY UPDATE"
        ),
        {"ids": ids},
    )
    LOCK_WAIT.observe(time.perf_counter() - started)
    return {row.id: row for row in rows}


def _shard_count() -> int:
    return max(1, min(16, get_settings().system_account_shards))


async def _system_account(conn, kind: str, currency: str):
    """Pick a random shard so concurrent requests stop queueing on one row."""
    return (
        await conn.execute(
            text(
                "SELECT id FROM accounts WHERE kind = :k AND currency = :c AND shard = :s"
            ),
            {"k": kind, "c": currency, "s": random.randrange(_shard_count())},
        )
    ).scalar_one()


async def _post(conn, client_id, kind, source, dest, legs, quote_id=None) -> dict:
    """Write transfer, entries, balances, outbox event and audit record.

    legs: (from_account, to_account, currency, amount). Caller holds the locks.
    """
    transfer_id = (
        await conn.execute(
            text(
                "INSERT INTO transfers (client_id, type, source_account_id, "
                "dest_account_id, source_amount, dest_amount, quote_id) "
                "VALUES (:c, :t, :s, :d, :sa, :da, :q) RETURNING id"
            ),
            {"c": client_id, "t": kind, "s": source, "d": dest,
             "sa": legs[0][3], "da": legs[-1][3], "q": quote_id},
        )
    ).scalar_one()

    entries = []
    for debit, credit, currency, amount in legs:
        entries.append((debit, currency, "debit", amount, -amount))
        entries.append((credit, currency, "credit", amount, amount))

    for account, currency, direction, amount, delta in sorted(entries, key=lambda e: e[0]):
        await conn.execute(
            text(
                "INSERT INTO ledger_entries "
                "(transfer_id, account_id, currency, direction, amount) "
                "VALUES (:t, :a, :c, :d, :m)"
            ),
            {"t": transfer_id, "a": account, "c": currency, "d": direction, "m": amount},
        )
        await conn.execute(
            text(
                "UPDATE accounts SET balance = balance + :x, "
                "version = version + 1 WHERE id = :a"
            ),
            {"x": delta, "a": account},
        )

    body = {"transfer_id": str(transfer_id), "type": kind,
            "source_amount": legs[0][3], "dest_amount": legs[-1][3]}
    await conn.execute(
        text(
            "INSERT INTO outbox_events (aggregate_id, type, payload) "
            "VALUES (:a, 'transfer.posted', CAST(:p AS jsonb))"
        ),
        {"a": transfer_id, "p": json.dumps(body)},
    )
    await conn.execute(
        text(
            "INSERT INTO audit_log (actor, action, target) "
            "VALUES (:a, :x, :t)"
        ),
        {"a": str(client_id), "x": f"transfer.{kind}", "t": str(transfer_id)},
    )
    return body


async def deposit(conn, client_id, account_id, amount: int) -> dict:
    currency = (
        await conn.execute(
            text("SELECT currency FROM accounts WHERE id = :i AND kind = 'wallet'"),
            {"i": account_id},
        )
    ).scalar()
    if currency is None:
        raise LedgerError(404, "account_not_found")
    external = await _system_account(conn, "external", currency)
    await _lock_accounts(conn, [external, account_id])
    return await _post(conn, client_id, "deposit", external, account_id,
                       [(external, account_id, currency, amount)])


async def transfer(conn, client_id, source, dest, amount: int) -> dict:
    if source == dest:
        raise LedgerError(422, "same_account")
    accounts = await _lock_accounts(conn, [source, dest])
    src, dst = accounts.get(source), accounts.get(dest)
    if src is None or src.client_id != client_id:
        raise LedgerError(404, "account_not_found")
    if dst is None or dst.kind != "wallet":
        raise LedgerError(404, "account_not_found")
    if src.currency != dst.currency:
        raise LedgerError(422, "currency_mismatch")
    if src.balance < amount:
        raise LedgerError(409, "insufficient_funds")
    return await _post(conn, client_id, "transfer", source, dest,
                       [(source, dest, src.currency, amount)])


async def fx_transfer(conn, client_id, quote_id, source, dest) -> dict:
    quote = (
        await conn.execute(
            text("SELECT * FROM fx_quotes WHERE id = :q AND client_id = :c FOR UPDATE"),
            {"q": quote_id, "c": client_id},
        )
    ).first()
    if quote is None:
        raise LedgerError(404, "quote_not_found")
    if quote.used_at is not None:
        raise LedgerError(409, "quote_used")

    house_src = await _system_account(conn, "house", quote.base)
    house_dst = await _system_account(conn, "house", quote.quote)
    accounts = await _lock_accounts(conn, [source, dest, house_src, house_dst])
    src, dst = accounts.get(source), accounts.get(dest)
    if src is None or src.client_id != client_id:
        raise LedgerError(404, "account_not_found")
    if dst is None or dst.kind != "wallet":
        raise LedgerError(404, "account_not_found")
    if (src.currency, dst.currency) != (quote.base, quote.quote):
        raise LedgerError(422, "currency_mismatch")
    if src.balance < quote.source_amount:
        raise LedgerError(409, "insufficient_funds")

    # clock_timestamp(), not now(): we may have waited on locks past expiry.
    used = await conn.execute(
        text(
            "UPDATE fx_quotes SET used_at = clock_timestamp() "
            "WHERE id = :q AND expires_at > clock_timestamp() RETURNING id"
        ),
        {"q": quote_id},
    )
    if used.first() is None:
        raise LedgerError(409, "quote_expired")

    return await _post(
        conn, client_id, "fx", source, dest,
        [(source, house_src, quote.base, quote.source_amount),
         (house_dst, dest, quote.quote, quote.dest_amount)],
        quote_id,
    )
