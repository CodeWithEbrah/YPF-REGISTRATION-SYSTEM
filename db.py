"""Database access. Each web request borrows one connection from a small pool.

DATABASE_URL must be Supabase's *transaction pooler* address (port 6543).
The pooler does not support prepared statements, so they are switched off.
Keeping connections open between requests (while Vercel keeps the app warm) saves
a slow new secure connection on every page.
"""
import os
import threading

from flask import g
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

_pool = None
_pool_lock = threading.Lock()


def pool():
    global _pool
    with _pool_lock:  # a cold start serves many requests at once: without this each made (and leaked) its own pool
        if _pool is None:
            _pool = ConnectionPool(
                os.environ["DATABASE_URL"],
                min_size=1,
                max_size=4,
                max_idle=120,                             # close connections unused for 2 minutes
                check=ConnectionPool.check_connection,    # replace a connection the server has dropped
                kwargs={
                    "autocommit": True,          # each statement saves at once; use `with db.transaction():` to group
                    "prepare_threshold": None,   # required by the transaction pooler
                    "row_factory": dict_row,     # rows come back as dicts: row["name"]
                },
            )
        return _pool


def get_db():
    """Borrow (once per request) and return a database connection."""
    if "db" not in g:
        g.db = pool().getconn()
    return g.db


def close_db(_error=None):
    db = g.pop("db", None)
    if db is not None:
        pool().putconn(db)  # the pool rolls back anything left unfinished


def one(sql, params=()):
    """Run a query and return the first row (or None)."""
    return get_db().execute(sql, params).fetchone()


def all_rows(sql, params=()):
    return get_db().execute(sql, params).fetchall()


def run(sql, params=()):
    """Run a statement and return how many rows it changed."""
    return get_db().execute(sql, params).rowcount


# --- Rate limiting: counts failures per key (e.g. IP address) in 10-minute windows ---

WINDOW = "date_bin('10 minutes', now(), timestamptz '2000-01-01')"


def is_blocked(key, limit=20):
    row = one(f"select hits from rate_limits where key = %s and window_start = {WINDOW}", (key,))
    return row is not None and row["hits"] >= limit


def over_limit(limits):
    """Count one use of each key in {key: limit}; True if any went over in this window. One query for busy endpoints."""
    rows = all_rows(
        f"""insert into rate_limits (key, window_start, hits)
            select k, {WINDOW}, 1 from unnest(%s::text[]) k
            on conflict (key, window_start) do update set hits = rate_limits.hits + 1 returning key, hits""",
        (sorted(limits),),  # same order every time, so two requests never wait on each other's rows
    )
    return any(r["hits"] > limits[r["key"]] for r in rows)


def add_failure(key):
    run(
        f"""insert into rate_limits (key, window_start, hits) values (%s, {WINDOW}, 1)
            on conflict (key, window_start) do update set hits = rate_limits.hits + 1""",
        (key,),
    )
