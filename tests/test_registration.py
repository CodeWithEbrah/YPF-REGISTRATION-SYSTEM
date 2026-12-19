"""Rules that need the real database (registration, the thank-you email). Everything runs in one transaction that is undone at the end,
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


@pytest.fixture(scope="module", autouse=True)
def close_pool():
    yield
    from db import pool
    pool().close()


def test_link_is_single_use_and_phone_belongs_to_one_person():
    from app import app
    from db import get_db, one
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
            # nor can a walk-in without email take over whoever owns the phone (a mistyped number at the gate)
            assert "someone else" in save_registration(ticket(None), "Walk In", "+254799999901")[0]
            # the same name is not taken for someone else (here refused only as a second ticket at one event)
            assert "someone else" not in save_registration(ticket(None), "guest a", "+254799999901")[0]
            raise psycopg.Rollback


def test_thank_you_is_sent_once_and_released_when_brevo_fails(monkeypatch):
    from app import app
    from brevo import BrevoError
    from db import get_db, one
    import routes.feedback as feedback

    monkeypatch.setenv("BREVO_THANKS_TEMPLATE_ID", "1")
    sent = []

    def brevo_down(*args, **kwargs):
        raise BrevoError("down")

    with app.app_context():
        with get_db().transaction():
            event = one("""insert into events (name, date) values ('TEST', (now() at time zone 'Africa/Nairobi')::date - 1)
                           returning id""")["id"]
            ticket_id = one("""insert into tickets (id, event_id, name, email, token_hash, status, checked_in_at)
                               values (%s, %s, 'T', 't@test.invalid', %s, 'checked_in', now()) returning id""",
                            (uuid.uuid4(), event, uuid.uuid4().hex))["id"]
            claimed = lambda: one("select thanks_sent_at from tickets where id = %s", (ticket_id,))["thanks_sent_at"]

            monkeypatch.setattr(feedback, "send_template_batch", brevo_down)
            with pytest.raises(BrevoError):
                feedback.send_thanks()
            assert claimed() is None  # released, so the next run tries again

            monkeypatch.setattr(feedback, "send_template_batch", lambda _, recipients, **kw: sent.append(recipients))
            feedback.send_thanks()
            assert claimed() is not None
            feedback.send_thanks()  # a second run never emails the same guest
            emailed = [email for batch in sent for email, _, _ in batch]
            assert emailed.count("t@test.invalid") == 1
            raise psycopg.Rollback
