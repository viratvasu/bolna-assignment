from fastapi import APIRouter

from app import queries
from app.db import Conn

router = APIRouter()


@router.get("/healthz")
async def healthz(conn: Conn):
    await queries.ping(conn)
    return {"status": "ok"}
