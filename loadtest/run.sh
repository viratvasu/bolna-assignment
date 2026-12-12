#!/usr/bin/env bash
# Step load test: runs load.js once per rate, holding each rate for DURATION,
# while sampling API + Postgres stats every 5 s.
#   loadtest/run.sh mixed 250 500 1000 2000
# Output per step in loadtest/results/: <mode>-<rate>.json (k6 summary),
# <mode>-<rate>.csv (system samples), <mode>-<rate>-queries.txt (top SQL).
set -euo pipefail
cd "$(dirname "$0")"
MODE=$1; shift
mkdir -p results
psql() { docker compose exec -T postgres psql -U usage -d usage -AtF, "$@"; }

# One sample row: container CPU/RAM/disk IO + Postgres counters.
sample() {
  local stats pg
  stats=$(docker stats --no-stream --format '{{.CPUPerc}},{{.MemUsage}},{{.BlockIO}}' \
    usage-service-api-1 usage-service-postgres-1 | tr '\n' ',')
  pg=$(psql -c "select
      (select count(*) from pg_stat_activity where datname = 'usage'),
      (select count(*) from pg_stat_activity where datname = 'usage' and state = 'active'),
      (select count(*) from pg_stat_activity where wait_event_type = 'Lock'),
      blks_hit, blks_read, xact_commit,
      (select num_timed + num_requested from pg_stat_checkpointer)
    from pg_stat_database where datname = 'usage'")
  echo "$(date +%s),${stats}${pg}"
}

for RATE in "$@"; do
  out="results/${MODE}${TAG:+_$TAG}-${RATE}"  # TAG names a variant run
  echo "== $MODE at $RATE req/s"
  psql -c "select pg_stat_statements_reset()" > /dev/null
  echo "time,api_cpu,api_mem,api_io,pg_cpu,pg_mem,pg_io,conns,active,lock_waits,blks_hit,blks_read,commits,checkpoints" > "$out.csv"
  (while true; do sample >> "$out.csv"; sleep 4; done) &
  recorder=$!
  k6 run -q -e MODE="$MODE" -e RATE="$RATE" --summary-export "$out.json" load.js || true
  kill "$recorder"; wait "$recorder" 2>/dev/null || true
  sample >> "$out.csv"
  psql -c "select calls, round(mean_exec_time::numeric, 2) as mean_ms,
      round(max_exec_time::numeric, 1) as max_ms, left(regexp_replace(query, '\s+', ' ', 'g'), 70)
    from pg_stat_statements order by total_exec_time desc limit 6" > "$out-queries.txt"
  sleep 10  # let the system settle before the next step
done
