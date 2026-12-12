"""API tests against the local Postgres (docker compose up postgres migrate).

Each test makes its own tenants with random keys, so tests don't see each other's data.
"""

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from app.main import app

T0 = datetime(2026, 1, 1, tzinfo=UTC)


@pytest.fixture
async def client():
    # Run the app's lifespan so the pool exists, then call it in-process.
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            yield c


@pytest.fixture
async def new_tenant(client):
    """Returns a function that creates a tenant and gives back its headers."""
    ids = []

    async def make():
        key = secrets.token_hex(16)
        async with app.state.pool.acquire() as conn:
            tid = await conn.fetchval(
                "INSERT INTO tenant (name, api_key_hash) VALUES ('test', $1) RETURNING id",
                hashlib.sha256(key.encode()).hexdigest(),
            )
        ids.append(tid)
        return {"X-API-Key": key}

    yield make
    async with app.state.pool.acquire() as conn:
        await conn.execute("DELETE FROM usage_event WHERE tenant_id = ANY($1)", ids)
        await conn.execute("DELETE FROM tenant WHERE id = ANY($1)", ids)


def event(minutes, event_type=1, quantity=1):
    ts = T0 + timedelta(minutes=minutes)
    return {
        "event_id": str(uuid.uuid4()),
        "ts": ts.isoformat(),
        "event_type": event_type,
        "quantity": quantity,
    }


async def test_healthz(client):
    r = await client.get("/healthz")
    assert r.status_code == 200


async def test_missing_or_unknown_key_is_401(client):
    assert (await client.post("/v1/events", json={"events": [event(0)]})).status_code == 401
    r = await client.post("/v1/events", json={"events": [event(0)]}, headers={"X-API-Key": "x"})
    assert r.status_code == 401


async def test_ingest_is_idempotent(client, new_tenant):
    h = await new_tenant()
    batch = {"events": [event(0), event(1)]}
    r = await client.post("/v1/events", json=batch, headers=h)
    assert r.json() == {"received": 2, "inserted": 2}
    r = await client.post("/v1/events", json=batch, headers=h)
    assert r.json() == {"received": 2, "inserted": 0}


async def test_invalid_batches_are_422(client, new_tenant):
    h = await new_tenant()
    assert (await client.post("/v1/events", json={"events": []}, headers=h)).status_code == 422
    too_many = {"events": [event(i) for i in range(1001)]}
    assert (await client.post("/v1/events", json=too_many, headers=h)).status_code == 422
    unknown_type = {"events": [event(0, event_type=999)]}
    assert (await client.post("/v1/events", json=unknown_type, headers=h)).status_code == 422


async def test_keyset_pagination(client, new_tenant):
    h = await new_tenant()
    sent = [event(i) for i in range(5)]
    await client.post("/v1/events", json={"events": sent}, headers=h)

    seen, params = [], {"from": T0.isoformat(), "to": (T0 + timedelta(days=1)).isoformat()}
    while True:
        page = (await client.get("/v1/usage", params={**params, "limit": 2}, headers=h)).json()
        seen += [e["event_id"] for e in page["events"]]
        if page["next_from"] is None:
            break
        params.update({"from": page["next_from"], "after_id": page["next_after_id"]})

    assert seen == [e["event_id"] for e in sent]  # all 5, in ts order, no repeats


async def test_tenants_only_see_their_own_events(client, new_tenant):
    a, b = await new_tenant(), await new_tenant()
    await client.post("/v1/events", json={"events": [event(0)]}, headers=a)
    params = {"from": T0.isoformat(), "to": (T0 + timedelta(days=1)).isoformat()}
    page = (await client.get("/v1/usage", params=params, headers=b)).json()
    assert page["events"] == []


async def test_range_over_31_days_is_rejected(client, new_tenant):
    h = await new_tenant()
    params = {"from": T0.isoformat(), "to": (T0 + timedelta(days=32)).isoformat()}
    assert (await client.get("/v1/usage", params=params, headers=h)).status_code == 422
    assert (await client.get("/v1/usage/summary", params=params, headers=h)).status_code == 422


async def test_summary_by_hour(client, new_tenant):
    h = await new_tenant()
    events = [event(0, 1, 5), event(30, 1, 7), event(90, 2, 1)]
    await client.post("/v1/events", json={"events": events}, headers=h)
    params = {"from": T0.isoformat(), "to": (T0 + timedelta(days=1)).isoformat(), "bucket": "hour"}
    rows = (await client.get("/v1/usage/summary", params=params, headers=h)).json()
    assert [(r["event_type"], r["quantity"], r["events"]) for r in rows] == [(1, 12, 2), (2, 1, 1)]
    assert [r["event_type_name"] for r in rows] == ["api_call", "storage_gb_hour"]
    assert rows[1]["bucket"].startswith("2026-01-01T01:00")


async def test_pool_exhausted_returns_503(client, new_tenant, monkeypatch):
    h = await new_tenant()
    await client.get("/healthz", headers=h)  # warm the API key cache
    monkeypatch.setattr("app.db.settings.pool_acquire_timeout_s", 0.1)
    pool = app.state.pool
    held = [await pool.acquire() for _ in range(pool.get_max_size())]
    try:
        r = await client.get("/healthz")
        assert r.status_code == 503
        assert r.headers["Retry-After"] == "1"
    finally:
        for conn in held:
            await pool.release(conn)


async def test_query_timeout_returns_503(client, new_tenant, monkeypatch):
    """A real Postgres statement timeout inside the summary route becomes 503, not 500."""

    async def slow_summary(conn, *args):
        async with conn.transaction():
            await conn.execute("SET LOCAL statement_timeout = 50")  # 50 ms, this query only
            await conn.execute("SELECT pg_sleep(1)")

    monkeypatch.setattr("app.queries.summarize", slow_summary)
    h = await new_tenant()
    params = {"from": T0.isoformat(), "to": (T0 + timedelta(days=1)).isoformat()}
    r = await client.get("/v1/usage/summary", params=params, headers=h)
    assert r.status_code == 503
    assert "shorter time range" in r.json()["detail"]
