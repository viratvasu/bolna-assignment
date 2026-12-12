from contextlib import asynccontextmanager
from typing import Annotated

import asyncpg
from fastapi import Depends, HTTPException, Request

from app.config import settings


async def create_pool() -> asyncpg.Pool:
    """Called once per worker from the FastAPI lifespan, never at import time."""
    return await asyncpg.create_pool(
        dsn=settings.database_url,
        min_size=settings.pool_min_size,
        max_size=settings.pool_max_size,
        server_settings={"statement_timeout": str(settings.statement_timeout_ms)},
    )


@asynccontextmanager
async def acquire(pool: asyncpg.Pool):
    """Borrow a connection. If none frees up in time, answer 503 instead of queueing forever."""
    try:
        conn = await pool.acquire(timeout=settings.pool_acquire_timeout_s)
    except TimeoutError:
        # Short-lived overload: the client can retry after a second.
        raise HTTPException(503, "Database busy, retry later", {"Retry-After": "1"}) from None
    try:
        yield conn
    finally:
        await pool.release(conn)


async def get_conn(request: Request):
    async with acquire(request.app.state.pool) as conn:
        yield conn


# scope="function": the connection goes back to the pool before the response is sent.
Conn = Annotated[asyncpg.Connection, Depends(get_conn, scope="function")]
