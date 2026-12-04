"""Registration rules against the real database. Everything runs in one transaction that is undone at the end,
so nothing is saved. Skipped when there is no DATABASE_URL (in .env or the environment). Run: python -m pytest"""
import os
import sys
import uuid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import psycopg  # noqa: E402
import pytest  # noqa: E402

from helpers import load_env_file  # noqa: E402

load_env_file()
pytestmark = pytest.mark.skipif(not os.environ.get("DATABASE_URL"), reason="needs DATABASE_URL")


def test_link_is_single_use_and_phone_belongs_to_one_person():
    from app import app
    from db import get_db, one, pool
    from routes.register import save_registration

    with app.app_context():
        with get_db().transaction():
            event = one("insert into events (name, date, is_test) values ('TEST', current_date, true) returning id")["id"]

            def ticket(email):
                return one("insert into tickets (id, event_id, name, email, token_hash) values (%s, %s, 'T', %s, %s) returning *",
                           (uuid.uuid4(), event, email, uuid.uuid4().hex))

            a = ticket("a@test.invalid")
            assert save_registration(a, "Guest A", "+254799999901")[0] is None
            assert "already been used" in save_registration(a, "Guest A", "+254799999901")[0]
            # someone else's email with A's phone is refused
            assert "different email" in save_registration(ticket("b@test.invalid"), "Guest B", "+254799999901")[0]
            # a gate guest without email can't be taken over by a link that has an email
            assert save_registration(ticket(None), "Gate guest", "+254799999902")[0] is None
            assert "someone else" in save_registration(ticket("c@test.invalid"), "Guest C", "+254799999902")[0]
            raise psycopg.Rollback
    pool().close()
