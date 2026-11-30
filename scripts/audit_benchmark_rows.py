"""READ-ONLY audit: did benchmark runs write rows into a real database?

    python -m scripts.audit_benchmark_rows --dsn-env AUDIT_DATABASE_URL
    python -m scripts.audit_benchmark_rows --from-ai-core-env          # reads DATABASE_URL / AI_USAGE_DATABASE_URL from ai-core/.env

What it does
  * opens ONE connection and runs everything inside a single BEGIN READ ONLY transaction with a statement timeout, and
    verifies the transaction is read-only before running anything (a write attempt would fail at the server);
  * identifies WHICH database it reached by class only (local / Supabase pooler + region / other remote) and a short
    non-reversible fingerprint; it never prints the DSN, the host name, a user name, a password or a project reference;
  * counts rows in ai_usage, ai_evaluations and ai_usage_calls that carry a benchmark marker (traffic_source = 'evaluation',
    a benchmark user id such as 'fs-bench-user' / 'bench', or a request id starting 'fs-'), with first/last timestamps and
    a per-day count, plus aggregate counts by traffic_source so the marked rows can be read in context;
  * prints no row contents: no user ids, no conversation ids, no message text.

It never deletes, updates or inserts. Any cleanup is a separate, explicitly approved step.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import sys
from pathlib import Path
from urllib.parse import urlparse

BENCH_USER_IDS = ("fs-bench-user", "bench")
TABLES = ("ai_usage", "ai_evaluations", "ai_usage_calls")
AI_CORE_ENV = Path(__file__).resolve().parents[1] / ".env"


def classify(dsn: str) -> dict:
    u = urlparse(dsn)
    host = (u.hostname or "").lower()
    kind = ("local" if host in ("localhost", "127.0.0.1", "::1") else
            "supabase-pooler" if host.endswith("pooler.supabase.com") else
            "supabase-direct" if host.endswith(".supabase.co") else "other-remote")
    region = host.split(".")[0].replace("aws-0-", "") if kind == "supabase-pooler" else None
    fingerprint = hashlib.sha256(f"{host}:{u.port}:{u.path}".encode()).hexdigest()[:10]
    return {"kind": kind, "region": region, "fingerprint": fingerprint}


def dsn_from_env_file() -> str:
    from dotenv import dotenv_values

    vals = dotenv_values(AI_CORE_ENV)
    return (vals.get("AI_USAGE_DATABASE_URL") or vals.get("DATABASE_URL") or "").strip()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dsn-env", help="name of an environment variable holding the DSN to audit")
    ap.add_argument("--from-ai-core-env", action="store_true", help="read the DSN from ai-core/.env (never printed)")
    ap.add_argument("--since", default="2026-11-01", help="only report per-day counts from this date (UTC)")
    args = ap.parse_args()
    dsn = os.environ.get(args.dsn_env, "").strip() if args.dsn_env else (dsn_from_env_file() if args.from_ai_core_env else "")
    if not dsn:
        print("no DSN given: use --dsn-env NAME or --from-ai-core-env")
        return 2

    import psycopg

    info = classify(dsn)
    print("database:", info)
    try:
        # A connection pooler in transaction mode (Supabase's) drops start-up options, so "-c default_transaction_read_only"
        # is NOT a guarantee there (found 2026-11-29: the check below refused to run). BEGIN READ ONLY is part of the
        # transaction itself, so the server enforces it whatever the pooler does; everything runs in this ONE transaction.
        conn = psycopg.connect(dsn, connect_timeout=15, autocommit=False)
        conn.read_only = True
    except Exception as exc:  # noqa: BLE001
        print("connect failed:", type(exc).__name__)          # the message can contain the host, so it is not printed
        return 1
    with conn:
        conn.execute("SET LOCAL statement_timeout = 20000")
        ro = conn.execute("SHOW transaction_read_only").fetchone()[0]
        print("session read-only:", ro)
        if ro != "on":
            print("refusing to continue: the session is not read-only")
            return 1
        for table in TABLES:
            cols = {r[0] for r in conn.execute(
                "select column_name from information_schema.columns where table_schema='public' and table_name=%s", (table,))}
            if not cols:
                print(f"\n== {table}: table not present")
                continue
            ts = "created_at" if "created_at" in cols else None
            total = conn.execute(f"select count(*) from {table}").fetchone()[0]
            print(f"\n== {table}: {total} rows in total; timestamp column: {ts}")
            preds: dict[str, str] = {}
            params: dict[str, object] = {"bench": list(BENCH_USER_IDS)}
            if "traffic_source" in cols:
                preds["traffic_source = 'evaluation'"] = "traffic_source = 'evaluation'"
            if "user_id" in cols:
                preds["user_id is a benchmark id"] = "user_id = ANY(%(bench)s)"
            if "request_id" in cols:
                preds["request_id starts 'fs-'"] = "request_id LIKE 'fs-%%'"
            if "traffic_source" in cols:
                print("   by traffic_source:", dict(conn.execute(
                    f"select coalesce(traffic_source,'<null>'), count(*) from {table} group by 1 order by 2 desc").fetchall()))
            for label, sql in preds.items():
                sel = f"count(*), min({ts}), max({ts})" if ts else "count(*), null, null"
                n, lo, hi = conn.execute(f"select {sel} from {table} where {sql}", params).fetchone()
                print(f"   {label}: {n} rows" + (f", first {lo}, last {hi}" if n and ts else ""))
            if preds:
                union = " OR ".join(f"({sql})" for sql in preds.values())
                n = conn.execute(f"select count(*) from {table} where {union}", params).fetchone()[0]
                print(f"   ANY benchmark marker: {n} rows")
                if "user_id" in cols:
                    # counts only: the fixed benchmark ids are ours, any other id is reported as a number, never printed
                    print("   by benchmark user id:", dict(conn.execute(
                        f"select user_id, count(*) from {table} where user_id = ANY(%(bench)s) group by 1 order by 2 desc",
                        params).fetchall()))
                    if "traffic_source" in cols:
                        nb, nd = conn.execute(
                            f"select count(*), count(distinct user_id) from {table} "
                            "where traffic_source = 'evaluation' and not (user_id = ANY(%(bench)s))", params).fetchone()
                        print(f"   marked 'evaluation' under another user id: {nb} rows, {nd} distinct ids")
                    nu = conn.execute(f"select count(distinct user_id) from {table} where traffic_source = 'user'").fetchone()[0]
                    print(f"   traffic_source = 'user': {nu} distinct user ids (these are the real-traffic rows)")
                if ts and n:
                    since = f"{args.since} 00:00:00+00"
                    rows = conn.execute(
                        f"select date_trunc('day', {ts})::date, count(*) from {table} "
                        f"where ({union}) and {ts} >= %(since)s group by 1 order by 1", {**params, "since": since}).fetchall()
                    print("   per day (UTC):", {str(d): c for d, c in rows})
    return 0


if __name__ == "__main__":
    sys.exit(main())
