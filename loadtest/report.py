"""Turn loadtest/results/*.json + *.csv into one markdown table.

uv run python loadtest/report.py
"""

import csv
import json
import re
from pathlib import Path

RESULTS = Path(__file__).parent / "results"
MB = {"B": 1e-6, "kB": 1e-3, "KiB": 1e-3, "MB": 1, "MiB": 1, "GB": 1e3, "GiB": 1e3}


def mb(text: str) -> float:
    """'512MiB / 2GiB' -> 512, '1.2GB / 300MB' -> 1200 (first value only)."""
    num, unit = re.match(r"([\d.]+)\s*([a-zA-Z]+)", text.strip()).groups()
    return float(num) * MB[unit]


def system(path: Path) -> dict:
    rows = list(csv.DictReader(path.open()))

    def cpu(col: str) -> list[float]:
        return [float(r[col].rstrip("%")) for r in rows]

    first, last = rows[0], rows[-1]
    hit = int(last["blks_hit"]) - int(first["blks_hit"])
    read = int(last["blks_read"]) - int(first["blks_read"])
    return {
        "api_cpu": max(cpu("api_cpu")),
        "pg_cpu": max(cpu("pg_cpu")),
        "pg_mem": max(mb(r["pg_mem"]) for r in rows),
        "active": max(int(r["active"]) for r in rows),
        "locks": max(int(r["lock_waits"]) for r in rows),
        "cache_hit": 100 * hit / max(hit + read, 1),
        "checkpoints": int(last["checkpoints"]) - int(first["checkpoints"]),
    }


def k6(path: Path) -> dict:
    m = json.loads(path.read_text())["metrics"]

    def p(kind: str, q: str) -> str:
        d = m.get(f"http_req_duration{{kind:{kind}}}", {})
        return f"{d[q]:.0f}" if q in d else "-"

    return {
        "rps": m["http_reqs"]["rate"],
        "eps": m.get("events_sent", {}).get("rate", 0),
        "err": 100 * m["http_req_failed"]["value"],
        "w95": p("write", "p(95)"),
        "w99": p("write", "p(99)"),
        "r95": p("read", "p(95)"),
        "r99": p("read", "p(99)"),
    }


def rate(path: Path) -> int:
    return int(path.stem.split("-")[1])


print(
    "| Mode | Target req/s | Achieved req/s | Events/s | Errors % | Write p95 / p99 ms | Read p95 / p99 ms"
    " | API CPU max % | PG CPU max % | PG RAM max MB | PG active conns | Lock waits"
    " | Cache hit % | Checkpoints |"
)
print("|" + "---|" * 14)
for j in sorted(RESULTS.glob("*.json"), key=lambda p: (p.stem.split("-")[0], rate(p))):
    k, s = k6(j), system(j.with_suffix(".csv"))
    print(
        f"| {j.stem.split('-')[0]} | {rate(j)} | {k['rps']:.0f} | {k['eps']:.0f} | {k['err']:.2f}"
        f" | {k['w95']} / {k['w99']} | {k['r95']} / {k['r99']}"
        f" | {s['api_cpu']:.0f} | {s['pg_cpu']:.0f} | {s['pg_mem']:.0f} | {s['active']}"
        f" | {s['locks']} | {s['cache_hit']:.1f} | {s['checkpoints']} |"
    )
