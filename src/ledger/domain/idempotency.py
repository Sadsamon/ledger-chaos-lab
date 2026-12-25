import hashlib
import json
from typing import Awaitable, Callable

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from ledger.domain.errors import LedgerError
from ledger.metrics import IDEMPOTENT_REPLAYS, REJECTIONS


async def run_once(
    engine: AsyncEngine,
    client_id,
    key: str,
    operation: str,
    payload: dict,
    work: Callable[[AsyncConnection], Awaitable[dict]],
) -> tuple[int, dict]:
    """Claim the key, do the work and store the response in ONE transaction.

    A concurrent duplicate blocks on the primary key until we commit, then
    replays our response. A crash rolls back the claim along with the money.
    """
    digest = hashlib.sha256(
        json.dumps([operation, payload], sort_keys=True).encode()
    ).hexdigest()
    params = {"c": client_id, "k": key, "h": digest}

    async with engine.begin() as conn:
        claimed = await conn.execute(
            text(
                "INSERT INTO idempotency_keys (client_id, key, request_hash) "
                "VALUES (:c, :k, :h) ON CONFLICT DO NOTHING RETURNING key"
            ),
            params,
        )
        if claimed.first() is None:
            row = (
                await conn.execute(
                    text(
                        "SELECT request_hash, response_code, response_body "
                        "FROM idempotency_keys WHERE client_id = :c AND key = :k"
                    ),
                    params,
                )
            ).one()
            if row.request_hash != digest:
                return 422, {"error": "idempotency_key_reused"}
            IDEMPOTENT_REPLAYS.inc()
            return row.response_code, row.response_body

        try:
            async with conn.begin_nested():  # undo partial work, keep the claim
                status, body = 201, await work(conn)
        except LedgerError as exc:
            REJECTIONS.labels(exc.code).inc()
            status, body = exc.status, {"error": exc.code}

        await conn.execute(
            text(
                "UPDATE idempotency_keys SET response_code = :s, "
                "response_body = CAST(:b AS jsonb) "
                "WHERE client_id = :c AND key = :k"
            ),
            {**params, "s": status, "b": json.dumps(body)},
        )
    return status, body
