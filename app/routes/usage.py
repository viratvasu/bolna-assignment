from typing import Annotated

from fastapi import APIRouter, Query

from app import queries
from app.auth import TenantId
from app.db import Conn
from app.schemas import SummaryQuery, SummaryRow, UsagePage, UsageQuery

router = APIRouter()


@router.get("/v1/usage", response_model=UsagePage)
async def usage(q: Annotated[UsageQuery, Query()], tenant_id: TenantId, conn: Conn):
    rows = await queries.list_events(
        conn, tenant_id, q.from_, q.to, q.after_id, q.event_type, q.limit
    )
    last = rows[-1] if len(rows) == q.limit else None  # a full page means there may be more
    return UsagePage(
        events=[dict(r) for r in rows],
        next_from=last["ts"] if last else None,
        next_after_id=last["event_id"] if last else None,
    )


@router.get("/v1/usage/summary", response_model=list[SummaryRow])
async def summary(q: Annotated[SummaryQuery, Query()], tenant_id: TenantId, conn: Conn):
    rows = await queries.summarize(conn, tenant_id, q.from_, q.to, q.bucket)
    return [dict(r) for r in rows]
