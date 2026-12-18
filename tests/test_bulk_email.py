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
