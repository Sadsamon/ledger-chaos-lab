"""Fake settlement provider with switchable failures."""
import asyncio
import random

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

app = FastAPI()


class Mode(BaseModel):
    fail_rate: float = Field(0, ge=0, le=1)
    delay: float = Field(0, ge=0, le=30)


mode = Mode()
settled: set[str] = set()
calls = 0


@app.post("/mode")
async def set_mode(new: Mode) -> Mode:
    global mode
    mode = new
    return mode


@app.post("/settle")
async def settle(payload: dict, idempotency_key: str = Header()) -> dict:
    await asyncio.sleep(mode.delay)
    if random.random() < mode.fail_rate:
        raise HTTPException(500, "injected_failure")
    global calls
    calls += 1
    duplicate = idempotency_key in settled
    settled.add(idempotency_key)
    return {"duplicate": duplicate}


@app.get("/stats")
async def stats() -> dict:
    return {"calls": calls, "unique": len(settled)}
