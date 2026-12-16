import hashlib

from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy import text


def hash_key(api_key: str) -> str:
    # Keys are 256-bit random values, so a fast hash is enough.
    return hashlib.sha256(api_key.encode()).hexdigest()


async def current_client(request: Request, x_api_key: str = Header()):
    async with request.app.state.engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT id, role FROM api_clients WHERE key_hash = :h"),
                {"h": hash_key(x_api_key)},
            )
        ).first()
    if row is None:
        raise HTTPException(401, "invalid_api_key")
    return row


async def admin_client(client=Depends(current_client)):
    if client.role != "admin":
        raise HTTPException(403, "admin_only")
    return client
