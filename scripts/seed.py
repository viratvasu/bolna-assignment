"""Fill the database with test data for load tests.

    uv run python -m scripts.seed                              # 1M events
    uv run python -m scripts.seed --rows 50000000 --reset      # wipe, then 50M

- ~1000 tenants with skewed volume: a few huge, many tiny (Zipf-like weights).
- 10 event types (app/constants.py), timestamps spread over the last 12 months.
- Rows are written oldest to newest, like real traffic, so one month's events
  sit together on disk. (Random order would scatter them over the whole table.)
- Writes loadtest/tenants.json (API key + share of traffic per tenant) so the
  load tests pick tenants with the same skew.

Fast bulk load: drop the primary key, COPY rows in parallel, rebuild the key
once at the end, then VACUUM ANALYZE. Building one index over sorted data at
the end is far cheaper than updating it for every row.
"""

import argparse
import asyncio
import hashlib
import json
import random
import secrets
import time
import uuid
from concurrent.futures import ProcessPoolExecutor
from datetime import UTC, datetime, timedelta
from itertools import accumulate
from pathlib import Path

import asyncpg

from app.config import settings
from app.constants import EventType

KEYS_FILE = Path("loadtest/tenants.json")
CHUNK = 100_000  # rows per COPY call
YEAR_S = 365 * 24 * 3600
COLUMNS = ["ts", "quantity", "event_id", "tenant_id", "event_type"]
EVENT_TYPES = [int(t) for t in EventType]
TYPE_WEIGHTS = [40, 15, 12, 8, 6, 5, 5, 4, 3, 2]  # api_call most common, same order as EventType


def copy_rows(chunks, total_rows, year_ago, tenant_ids, cum_weights, worker) -> int:
    """Runs in its own process with its own connection, so COPYs run in parallel."""
    return asyncio.run(_copy_rows(chunks, total_rows, year_ago, tenant_ids, cum_weights, worker))


async def _copy_rows(chunks, total_rows, year_ago, tenant_ids, cum_weights, worker):
    """Writes the given chunks. Chunk k holds events k*CHUNK .. (k+1)*CHUNK in time order."""
    rng = random.Random(worker)
    step_s = YEAR_S / total_rows  # average gap between two events
    conn = await asyncpg.connect(settings.database_url)
    try:
        for k in chunks:
            first = k * CHUNK
            n = min(CHUNK, total_rows - first)
            tenants = rng.choices(tenant_ids, cum_weights=cum_weights, k=n)
            types = rng.choices(EVENT_TYPES, weights=TYPE_WEIGHTS, k=n)
            records = [
                (
                    year_ago + timedelta(seconds=(first + i + rng.random()) * step_s),
                    rng.randint(1, 100),
                    uuid.UUID(int=rng.getrandbits(128), version=4),
                    tenant,
                    event_type,
                )
                for i, (tenant, event_type) in enumerate(zip(tenants, types))
            ]
            await conn.copy_records_to_table("usage_event", records=records, columns=COLUMNS)
    finally:
        await conn.close()
    return len(chunks)


async def create_tenants(conn, count: int) -> list[dict]:
    keys = [f"key-{secrets.token_hex(16)}" for _ in range(count)]
    hashes = [hashlib.sha256(k.encode()).hexdigest() for k in keys]
    names = [f"tenant-{i:04d}" for i in range(1, count + 1)]
    rows = await conn.fetch(
        "INSERT INTO tenant (name, api_key_hash) SELECT * FROM unnest($1::text[], $2::text[]) "
        "RETURNING id, api_key_hash",
        names,
        hashes,
    )
    id_by_hash = {r["api_key_hash"]: r["id"] for r in rows}
    # Zipf-like: tenant #1 gets the most events, tenant #1000 the fewest.
    weights = [1 / rank**1.1 for rank in range(1, count + 1)]
    total = sum(weights)
    return [
        {"tenant_id": id_by_hash[h], "key": k, "share": w / total}
        for k, h, w in zip(keys, hashes, weights)
    ]


async def load_rows(args, tenants) -> None:
    # The year is cut into chunks in time order. Worker w takes chunks w, w+W, w+2W...
    # so all workers move through the year together and rows land on disk in time order.
    tenant_ids = [t["tenant_id"] for t in tenants]
    cum_weights = list(accumulate(t["share"] for t in tenants))
    n_chunks = -(-args.rows // CHUNK)  # ceil
    year_ago = datetime.now(UTC) - timedelta(seconds=YEAR_S)
    loop = asyncio.get_running_loop()
    with ProcessPoolExecutor(args.workers) as pool:
        await asyncio.gather(
            *(
                loop.run_in_executor(
                    pool,
                    copy_rows,
                    list(range(w, n_chunks, args.workers)),
                    args.rows,
                    year_ago,
                    tenant_ids,
                    cum_weights,
                    w,
                )
                for w in range(args.workers)
            )
        )


async def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--rows", type=int, default=1_000_000)
    p.add_argument("--tenants", type=int, default=1000)
    p.add_argument("--workers", type=int, default=4, help="parallel COPY processes")
    p.add_argument("--reset", action="store_true", help="delete all tenants and events first")
    args = p.parse_args()
    if min(args.rows, args.tenants, args.workers) < 1:
        p.error("--rows, --tenants and --workers must be at least 1")

    conn = await asyncpg.connect(settings.database_url)
    # The seed drops the primary key for a few minutes. Writes from the API in that
    # window would skip duplicate checks, so refuse while anyone else is connected.
    others = await conn.fetchval(
        "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
        "AND backend_type = 'client backend' AND pid <> pg_backend_pid()"
    )
    if others:
        raise SystemExit(f"{others} other connections open. Stop the API: docker compose stop api")
    if args.reset:
        # No RESTART IDENTITY: new tenants get new ids, so an old API key still
        # cached by a running API can never point at a new tenant's data.
        await conn.execute("TRUNCATE usage_event, tenant")
    elif await conn.fetchval("SELECT EXISTS (SELECT 1 FROM tenant)"):
        raise SystemExit("Database already has data. Add --reset to wipe it first.")

    tenants = await create_tenants(conn, args.tenants)
    KEYS_FILE.parent.mkdir(exist_ok=True)
    KEYS_FILE.write_text(json.dumps(tenants))
    print(f"{len(tenants)} tenants, keys in {KEYS_FILE}")

    t0 = time.perf_counter()
    await conn.execute("ALTER TABLE usage_event DROP CONSTRAINT IF EXISTS usage_event_pkey")
    try:
        await load_rows(args, tenants)
        t_load = time.perf_counter()
        print(
            f"COPY: {args.rows:,} rows in {t_load - t0:.0f}s ({args.rows / (t_load - t0):,.0f}/s)"
        )
    finally:
        # Runs even if the load fails or is stopped, so the table never stays without its key.
        t_load = time.perf_counter()
        await conn.execute("SET maintenance_work_mem = '1GB'")
        await conn.execute("SET max_parallel_maintenance_workers = 3")
        await conn.execute("ALTER TABLE usage_event ADD PRIMARY KEY (tenant_id, ts, event_id)")
        t_pk = time.perf_counter()
        print(f"primary key: {t_pk - t_load:.0f}s")

    await conn.execute("VACUUM (ANALYZE) usage_event")
    t_end = time.perf_counter()
    print(f"VACUUM ANALYZE: {t_end - t_pk:.0f}s")

    table, index, total = await conn.fetchrow(
        "SELECT pg_size_pretty(pg_relation_size('usage_event')), "
        "pg_size_pretty(pg_indexes_size('usage_event')), "
        "pg_size_pretty(pg_total_relation_size('usage_event'))"
    )
    await conn.close()

    top, bottom = tenants[0]["share"], tenants[-1]["share"]
    print(f"total: {t_end - t0:.0f}s ({args.rows / (t_end - t0):,.0f} rows/s overall)")
    print(f"sizes: table {table}, primary key {index}, total {total}")
    print(
        f"skew: largest tenant ~{top * args.rows:,.0f} events, smallest ~{bottom * args.rows:,.0f}"
    )


if __name__ == "__main__":
    asyncio.run(main())
