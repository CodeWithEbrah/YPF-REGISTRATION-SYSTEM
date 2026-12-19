"""Bulk email: turning typed text into email HTML, and reading typed addresses. Run: python -m pytest"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from routes.bulk_email import format_body, parse_emails  # noqa: E402


def test_paragraphs_bold_links_and_name():
    html = format_body("Dear {name},\n\nSee **you** at https://ypfkenya.org.\nBye", "Jane")
    assert html.count("<p ") == 2
    assert "Dear Jane," in html
    assert "<strong>you</strong>" in html
    assert '<a href="https://ypfkenya.org"' in html  # the full stop is not part of the link
    assert "<br>Bye" in html


def test_typed_html_is_shown_as_text_not_run():
    html = format_body('<script>alert(1)</script> & "quotes"', "x")
    assert "<script>" not in html
    assert "&lt;script&gt;" in html


def test_addresses_split_cleaned_and_deduplicated():
    good, bad = parse_emails(" A@x.org, b@y.com;\n<a@x.org>  nope  c@z.co.ke")
    assert good == ["a@x.org", "b@y.com", "c@z.co.ke"]
    assert bad == ["nope"]


def test_send_time_rules():
    from datetime import datetime

    from helpers import EAT
    from routes.bulk_email import send_time

    now = datetime(2026, 12, 18, 12, 0, tzinfo=EAT)
    f = {"when": "later", "send_at": "2026-12-19T09:00", "extra_emails": ""}
    assert send_time({**f, "when": "now"}, now) == (None, None)
    assert send_time(f, now) == (datetime(2026, 12, 19, 9, 0, tzinfo=EAT), None)  # read as Kenya time
    assert send_time({**f, "send_at": ""}, now)[1]
    assert send_time({**f, "send_at": "2026-12-18T12:02"}, now)[1]  # too soon
    assert send_time({**f, "send_at": "2026-12-25T09:00"}, now)[0]  # a list can go a week ahead
    assert "3 days" in send_time({**f, "send_at": "2026-12-25T09:00", "extra_emails": "a@x.org"}, now)[1]


# --- The whole send, with Brevo and the database faked: nothing is emailed or saved ---

def admin_client(monkeypatch):
    for name, value in {"DATABASE_URL": "unused", "SECRET_KEY": "test", "TOKEN_SECRET": "test", "BASE_URL": "http://x"}.items():
        monkeypatch.setenv(name, os.environ.get(name) or value)
    import time

    import auth
    import routes.bulk_email as bulk
    from app import app

    user = {"role": "admin", "active": True, "must_change_password": False, "password_hash": "h", "email": "me@ypf.org"}
    calls = {"campaign": [], "html": [], "log": []}
    monkeypatch.setattr(auth, "one", lambda *a: user)
    monkeypatch.setattr(bulk, "one", lambda sql, *a: None if "events" in sql else user)
    monkeypatch.setattr(bulk, "all_rows", lambda *a: [])
    monkeypatch.setattr(bulk, "run", lambda sql, args: calls["log"].append(args) or 1)
    monkeypatch.setattr(bulk, "senders", lambda: [{"id": 2, "name": "YPF", "email": "noreply@ypfkenya.org"}])
    monkeypatch.setattr(bulk, "contact_lists", lambda: [{"id": 7, "name": "All YPF", "count": 1234}])
    monkeypatch.setattr(bulk, "send_campaign", lambda *a, scheduled_at=None: calls["campaign"].append((a, scheduled_at)) or 99)
    monkeypatch.setattr(bulk, "send_html", lambda *a, scheduled_at=None: calls["html"].append((a, scheduled_at)))
    client = app.test_client()
    with client.session_transaction() as s:
        s.update(user_id=1, name="Jane Admin", role="admin", seen=time.time(), csrf="c", pw=auth.password_marker("h"))
    return client, calls


FORM = {"csrf": "c", "action": "send", "sender_id": "2", "look": "ypf", "subject": "Hello", "body": "Dear {name},",
        "list_id": "7", "extra_emails": "a@x.org, b@y.com", "when": "now"}


def test_send_now_goes_to_the_list_and_typed_addresses_and_is_logged(monkeypatch):
    client, calls = admin_client(monkeypatch)
    assert client.post("/admin/email/", data=FORM).status_code == 302
    (args, at), = calls["campaign"]
    assert args[4] == 7 and at is None and "{{ unsubscribe }}" in args[3]
    (args, at), = calls["html"]
    assert args[3] == ["a@x.org", "b@y.com"] and at is None
    (log,) = calls["log"]
    assert log[0] == "Jane Admin" and log[4] == "All YPF" and log[6] == ["a@x.org", "b@y.com"] and log[8] == 99


def test_scheduled_send_keeps_its_time_and_bad_times_send_nothing(monkeypatch):
    from datetime import datetime, timedelta

    from helpers import EAT

    client, calls = admin_client(monkeypatch)
    later = (datetime.now(EAT) + timedelta(days=2)).replace(second=0, microsecond=0)
    client.post("/admin/email/", data={**FORM, "when": "later", "send_at": later.strftime("%Y-%m-%dT%H:%M")})
    assert calls["campaign"][0][1] == later and calls["html"][0][1] == later

    calls["campaign"].clear(), calls["html"].clear()
    too_far = (later + timedelta(days=5)).strftime("%Y-%m-%dT%H:%M")  # typed-in addresses: 3 days at most
    for bad in ("", too_far):
        assert client.post("/admin/email/", data={**FORM, "when": "later", "send_at": bad}).status_code == 400
    assert calls["campaign"] == [] and calls["html"] == []
