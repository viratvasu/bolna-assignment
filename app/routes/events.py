from fastapi import APIRouter

from app import queries
from app.auth import TenantId
from app.db import Conn
from app.schemas import EventBatch, IngestResult

router = APIRouter()


@router.post("/v1/events", response_model=IngestResult)
async def ingest(batch: EventBatch, tenant_id: TenantId, conn: Conn):
    inserted = await queries.insert_events(conn, tenant_id, batch.events)
    return IngestResult(received=len(batch.events), inserted=inserted)
