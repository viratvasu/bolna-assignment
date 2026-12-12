"""All SQL lives here. Raw SQL with $n parameters, no ORM.

Every usage_event query filters on tenant_id and a ts range, so it is a range
scan on the primary key (tenant_id, ts, event_id).
"""

import asyncpg

from app.schemas import Event


async def ping(conn: asyncpg.Connection) -> None:
    await conn.fetchval("SELECT 1")


async def tenant_id_for_key(conn: asyncpg.Connection, key_hash: str) -> int | None:
    return await conn.fetchval("SELECT id FROM tenant WHERE api_key_hash = $1", key_hash)


async def insert_events(conn: asyncpg.Connection, tenant_id: int, events: list[Event]) -> int:
    """One statement for the whole batch: each column goes as one array and
    unnest() turns the arrays back into rows. Existing event_ids are skipped.
    Returns how many rows were inserted."""
    status = await conn.execute(
        """
        INSERT INTO usage_event (ts, quantity, event_id, tenant_id, event_type)
        SELECT ts, quantity, event_id, $1, event_type
        FROM unnest($2::timestamptz[], $3::bigint[], $4::uuid[], $5::smallint[])
            AS t(ts, quantity, event_id, event_type)
        ON CONFLICT DO NOTHING
        """,
        tenant_id,
        [e.ts for e in events],
        [e.quantity for e in events],
        [e.event_id for e in events],
        [e.event_type for e in events],
    )
    return int(status.split()[-1])  # status looks like "INSERT 0 <rows>"


async def list_events(conn, tenant_id, from_, to, after_id, event_type, limit):
    """Keyset pagination: the page starts strictly after (from_, after_id), so
    the index seeks straight there. No OFFSET."""
    return await conn.fetch(
        """
        SELECT event_id, ts, event_type, quantity
        FROM usage_event
        WHERE tenant_id = $1
          AND (ts, event_id) > ($2, $3)
          AND ts < $4
          AND ($5::smallint IS NULL OR event_type = $5)
        ORDER BY ts, event_id
        LIMIT $6
        """,
        tenant_id,
        from_,
        after_id,
        to,
        event_type,
        limit,
    )


async def summarize(conn, tenant_id, from_, to, bucket):
    """sum(quantity) and count per bucket ('hour' or 'day', in UTC) and event_type."""
    return await conn.fetch(
        """
        SELECT date_trunc($4, ts, 'UTC') AS bucket,
               event_type,
               sum(quantity)::bigint AS quantity,
               count(*) AS events
        FROM usage_event
        WHERE tenant_id = $1 AND ts >= $2 AND ts < $3
        GROUP BY 1, 2
        ORDER BY 1, 2
        """,
        tenant_id,
        from_,
        to,
        bucket,
    )
