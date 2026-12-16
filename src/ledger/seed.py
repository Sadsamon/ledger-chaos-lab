"""Create an API client and print its key once: python -m ledger.seed NAME [admin]"""
import asyncio
import secrets
import sys

from sqlalchemy import text

from ledger.api.auth import hash_key
from ledger.config import get_settings
from ledger.db.engine import build_engine


async def create_client(engine, name: str, role: str = "client") -> str:
    key = secrets.token_urlsafe(32)
    async with engine.begin() as conn:
        await conn.execute(
            text("INSERT INTO api_clients (name, key_hash, role) VALUES (:n, :h, :r)"),
            {"n": name, "h": hash_key(key), "r": role},
        )
    return key


async def main() -> None:
    engine = build_engine(get_settings())
    print(await create_client(engine, sys.argv[1], *sys.argv[2:3]))
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
