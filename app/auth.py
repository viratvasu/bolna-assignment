import hashlib
import time
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request

from app import queries
from app.config import settings
from app.db import acquire

# sha256(api key) -> (tenant_id, expires_at). One cache per worker process.
_cache: dict[str, tuple[int, float]] = {}


async def get_tenant_id(request: Request, x_api_key: str | None = Header(default=None)) -> int:
    """tenant_id always comes from the API key, never from the request body."""
    if not x_api_key:
        raise HTTPException(401, "Missing X-API-Key")

    key_hash = hashlib.sha256(x_api_key.encode()).hexdigest()
    hit = _cache.get(key_hash)
    if hit and hit[1] > time.monotonic():
        return hit[0]

    async with acquire(request.app.state.pool) as conn:
        tenant_id = await queries.tenant_id_for_key(conn, key_hash)
    if tenant_id is None:
        raise HTTPException(401, "Invalid API key")

    _cache[key_hash] = (tenant_id, time.monotonic() + settings.api_key_cache_ttl_s)
    return tenant_id


TenantId = Annotated[int, Depends(get_tenant_id)]
