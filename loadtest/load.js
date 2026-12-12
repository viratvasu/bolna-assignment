// k6 load test. One script, three modes:
//   MODE=write  only POST /v1/events
//   MODE=read   only GET /v1/usage and /v1/usage/summary
//   MODE=mixed  80% writes, 20% reads
// RATE requests/s are started for DURATION, whether the API keeps up or not
// (constant-arrival-rate), so slowness shows up in latency instead of hiding.
import http from "k6/http";
import { check } from "k6";
import { Counter } from "k6/metrics";
import { SharedArray } from "k6/data";

const MODE = __ENV.MODE || "mixed";
const RATE = Number(__ENV.RATE || 100);
const DURATION = __ENV.DURATION || "60s";
const BASE_URL = __ENV.BASE_URL || "http://localhost:8000";
const DAY_MS = 24 * 3600 * 1000;
const SKIP_30D = __ENV.SKIP_30D === "1"; // drop the 30-day summary from reads
const OLD_DATA = __ENV.OLD_DATA === "1"; // reads end 2-10 days ago, away from load-test writes

export const options = {
  scenarios: {
    load: {
      executor: "constant-arrival-rate",
      rate: RATE,
      timeUnit: "1s",
      duration: DURATION,
      preAllocatedVUs: Math.max(50, RATE),
      maxVUs: Math.max(200, RATE * 4),
    },
  },
  thresholds: {
    http_req_failed: ["rate<0.01"],
    "http_req_duration{kind:write}": ["p(95)<200", "p(99)<500"],
    "http_req_duration{kind:read}": ["p(95)<500", "p(99)<1000"],
  },
  summaryTrendStats: ["avg", "med", "p(95)", "p(99)", "max"],
};

// Keys written by scripts/seed.py: [{tenant_id, key, share}]. Shared by all VUs.
const tenants = new SharedArray("tenants", () => JSON.parse(open("./tenants.json")));

const eventsSent = new Counter("events_sent");

// Batch size per write: mostly small, sometimes big (average ~75).
function batchSize() {
  const r = Math.random();
  if (r < 0.7) return 1 + Math.floor(Math.random() * 50);
  if (r < 0.9) return 100;
  if (r < 0.98) return 250;
  return 1000;
}

// Pick a tenant with the same skew as the seed data (big tenants more often).
function pickKey() {
  let r = Math.random();
  for (const t of tenants) {
    r -= t.share;
    if (r <= 0) return t.key;
  }
  return tenants[tenants.length - 1].key;
}

function write(key) {
  const now = Date.now();
  const events = [];
  const n = batchSize();
  for (let i = 0; i < n; i++) {
    events.push({
      event_id: crypto.randomUUID(),
      ts: new Date(now - Math.floor(Math.random() * 5000)).toISOString(),
      event_type: 1 + Math.floor(Math.random() * 10),
      quantity: 1 + Math.floor(Math.random() * 100),
    });
  }
  const res = http.post(`${BASE_URL}/v1/events`, JSON.stringify({ events }), {
    headers: { "X-API-Key": key, "Content-Type": "application/json" },
    tags: { kind: "write", name: "POST /v1/events" },
  });
  check(res, { "write 200": (r) => r.status === 200 });
  eventsSent.add(n);
}

// Reads look like a dashboard: recent event list, today by hour, last 30 days by day.
function read(key) {
  const now = Date.now() - (OLD_DATA ? (2 + Math.random() * 8) * DAY_MS : 0);
  const r = Math.random() * (SKIP_30D ? 0.9 : 1); // 0.9 cuts off the 30-day branch
  let path, name;
  if (r < 0.6) {
    path = `/v1/usage?from=${iso(now - DAY_MS)}&to=${iso(now)}&limit=100`;
    name = "GET /v1/usage";
  } else if (r < 0.9) {
    path = `/v1/usage/summary?from=${iso(now - DAY_MS)}&to=${iso(now)}&bucket=hour`;
    name = "GET /v1/usage/summary 1d";
  } else {
    path = `/v1/usage/summary?from=${iso(now - 30 * DAY_MS)}&to=${iso(now)}&bucket=day`;
    name = "GET /v1/usage/summary 30d";
  }
  const res = http.get(BASE_URL + path, {
    headers: { "X-API-Key": key },
    tags: { kind: "read", name },
  });
  check(res, { "read 200": (r) => r.status === 200 });
}

function iso(ms) {
  return new Date(ms).toISOString();
}

export default function () {
  const key = pickKey();
  if (MODE === "write" || (MODE === "mixed" && Math.random() < 0.8)) write(key);
  else read(key);
}
