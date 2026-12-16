from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import text

from ledger.api.auth import admin_client

router = APIRouter(prefix="/admin", dependencies=[Depends(admin_client)])


@router.get("/dead-letters")
async def list_dead_letters(request: Request) -> list[dict]:
    async with request.app.state.engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT id, event_id, error, attempts, created_at FROM dead_letters "
                "WHERE replayed_at IS NULL ORDER BY id DESC LIMIT 100"
            )
        )
        return [dict(row._mapping) for row in rows]


@router.post("/dead-letters/{letter_id}/replay")
async def replay(letter_id: int, request: Request, client=Depends(admin_client)) -> dict:
    async with request.app.state.engine.begin() as conn:
        event_id = (
            await conn.execute(
                text(
                    "UPDATE dead_letters SET replayed_at = now() "
                    "WHERE id = :i AND replayed_at IS NULL RETURNING event_id"
                ),
                {"i": letter_id},
            )
        ).scalar()
        if event_id is None:
            raise HTTPException(404, "dead_letter_not_found")
        await conn.execute(
            text(
                "UPDATE outbox_events SET attempts = 0, published_at = NULL, "
                "next_attempt_at = now() WHERE id = :e"
            ),
            {"e": event_id},
        )
        await conn.execute(
            text(
                "INSERT INTO audit_log (actor, action, target) "
                "VALUES (:a, 'dead_letter.replay', :t)"
            ),
            {"a": str(client.id), "t": str(event_id)},
        )
    return {"status": "requeued"}
