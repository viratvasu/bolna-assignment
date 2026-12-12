# usage-service

Usage events per tenant: write them, query them. FastAPI + asyncpg + PostgreSQL 17.

## Run

```bash
docker compose up --build
```

Starts Postgres, creates the tables, then the API on http://localhost:8000 (docs at `/docs`).

## Other commands

```bash
uv sync --all-groups              # local Python deps (tests, seed, load test)
uv run pytest                     # tests, needs Postgres running

docker compose stop api           # seed: stop the API first
uv run python -m scripts.seed --rows 50000000 --workers 6   # --reset wipes first
docker compose up -d api

loadtest/run.sh write 250 500 1000 2000   # load test (needs k6): mode, then req/s steps
uv run python loadtest/report.py          # results table
```

Settings: copy `.env.example` to `.env`.

## API

All `/v1` calls need `X-API-Key`; the tenant comes from the key.

| Call | |
|---|---|
| `POST /v1/events` | 1–1000 events `{event_id, ts, event_type, quantity}`. Repeated `event_id` is skipped. |
| `GET /v1/usage?from=&to=` | Events, oldest first. Next page: pass `next_from` / `next_after_id` back as `from` / `after_id`. |
| `GET /v1/usage/summary?from=&to=&bucket=hour\|day` | Sum and count per bucket and event type. |
| `GET /healthz` | 200 if the DB answers. |

Max range 31 days. DB busy or query too slow -> 503.

## Design decisions

- **No FK on `tenant_id`**: saves a lookup + lock per insert; tenant comes from the API key anyway.
- **Primary key `(tenant_id, ts, event_id)`, no other index.** The PK is also an index,
  sorted by tenant, then time, then event_id (like a phone book: surname, then first name).
  Every read is "one tenant, one time range", so Postgres jumps straight there and reads
  in order, which also gives pagination for free. `event_id` keeps two events at the same
  time unique, and a retried event is skipped (`ON CONFLICT DO NOTHING`).
- **No auto-increment id**: nothing queries by it, and it would need a second index.
- **Column order `ts, quantity, event_id, tenant_id, event_type` (8, 8, 16, 4, 2 bytes).**
  An 8-byte column must start at an 8-byte boundary, so a small column before a big one
  leaves empty padding. Big first = no gaps: 38 bytes per row instead of 48 (~400 MB per 50M rows).
- **No partitions yet**: add monthly ones when old data has to be dropped.
- **Async + asyncpg, raw SQL, no ORM**: requests mostly wait on the DB.
- **One uvicorn worker per core**, one pool each: 4 x 10 = 40 DB connections, under `max_connections`.
- **Batched writes**: one `INSERT ... SELECT FROM unnest(...)` per batch.
- **Keyset pagination**, no OFFSET.
- **SQLAlchemy only for migrations** (`models.py` + autogenerate); the app never imports it.

## Performance

### Test machine

Everything ran on one laptop at the same time, so treat the numbers as a floor.

- MacBook, Apple M4 (10 cores), 16 GB RAM, ~375 other processes running (browser, IDE, Docker...).
- Docker limits: **API 4 CPUs / 2 GB** (4 workers), **Postgres 4 CPUs / 4 GB** (`shared_buffers` 1 GB).
- k6 ran on the same laptop, outside Docker, sharing the same cores.
- Table already had **56M rows** (~6 GB, more than Postgres RAM); the write tests grew it to 76M.

### Seed

- **50M rows in ~3 min** (parallel COPY ~520k rows/s, then PK build). Table 3.3 GB + PK 2.4 GB.
- Noticed: with random timestamps the 30-day summary for the biggest tenant took
  **42 s**. Its rows were spread over most of the table.
- Fix: seed in time order (like real traffic) and `work_mem` 4 -> 16 MB.
- Result: same query **0.74–2.2 s**; seed also went from 8.5 to 3 min.

### Load test

- **Writes: 2000 req/s (~155k events/s), 0 errors, p99 370 ms.** Both containers near full CPU.
- **Reads: 1000 req/s, 0 errors, p99 358 ms.**
- Mistake in our test: the write runs went first and put 3.6M rows into the biggest
  tenant's last 24 h (150x normal), so the first read runs spiked (62% errors at 100 req/s).
  Reads were rerun on 2–10 day old data (list + 1-day summary); that's the number above.

| test | req/s | errors | p95 / p99 |
|---|---|---|---|
| write | 2000 | 0% | 190 / 370 ms |
| read | 1000 | 0% | 71 / 358 ms |

### What breaks first (and at 10x)

Summaries over big ranges: their time grows with the rows in the range (the 30-day
summary for the biggest tenant is already 0.7–2 s). At 10x data they time out.
Writes would also need more CPU, and data would far outgrow RAM.

Ways to fix (not built yet):
1. **Hourly totals table** refreshed every minute: a 30-day summary reads ~7k rows, not ~760k.
2. **Old totals + recent raw** merged by timestamp, so it's always up to date.
3. **Separate analytics DB** (e.g. ClickHouse) if data grows fast.
4. Keep slow reads from taking the writes' DB connections.

## Files

```
app/                  API (routes, SQL in queries.py, auth, settings)
migrations/           tables (models.py) + Alembic migrations
tests/test_api.py     integration tests
scripts/seed.py       bulk test data, writes API keys to loadtest/tenants.json
loadtest/             k6 script (load.js), step runner + stats (run.sh), report.py
```

## Schema change

Edit `migrations/models.py`, then:

```bash
uv run --group migrations alembic revision --autogenerate --rev-id 0003 -m "what changed"
uv run --group migrations alembic upgrade head
```
