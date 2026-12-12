from contextlib import asynccontextmanager

import asyncpg
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.db import create_pool
from app.routes import events, health, usage


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Runs once per uvicorn worker: each worker gets its own pool.
    app.state.pool = await create_pool()
    yield
    await app.state.pool.close()


app = FastAPI(title="usage-service", lifespan=lifespan)
app.include_router(events.router)
app.include_router(usage.router)
app.include_router(health.router)


@app.exception_handler(asyncpg.QueryCanceledError)
async def query_timeout(request: Request, exc: asyncpg.QueryCanceledError):
    """A query ran past STATEMENT_TIMEOUT_MS. Answer 503, not a crash (500).
    No Retry-After: the same query would likely time out again, so ask for less data."""
    return JSONResponse(
        status_code=503,
        content={"detail": "Query took too long; use a shorter time range"},
    )
