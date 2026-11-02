"""Database access. One short-lived connection per web request.

DATABASE_URL must be Supabase's *transaction pooler* address (port 6543).
The pooler does not support prepared statements, so they are switched off.
"""
import os

import psycopg
from flask import g
from psycopg.rows import dict_row


def get_db():
    """Open (once per request) and return the database connection."""
    if "db" not in g:
        g.db = psycopg.connect(
            os.environ["DATABASE_URL"],
            autocommit=True,          # each statement saves at once; use `with db.transaction():` to group
            prepare_threshold=None,   # required by the transaction pooler
            row_factory=dict_row,     # rows come back as dicts: row["name"]
        )
    return g.db


def close_db(_error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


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


def add_failure(key):
    run(
        f"""insert into rate_limits (key, window_start, hits) values (%s, {WINDOW}, 1)
            on conflict (key, window_start) do update set hits = rate_limits.hits + 1""",
        (key,),
    )
