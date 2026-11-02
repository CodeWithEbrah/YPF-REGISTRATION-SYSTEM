"""Quick checks for the cleaning and token helpers. Run: python -m pytest"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("TOKEN_SECRET", "test-secret")

from helpers import clean_email, clean_phone, hash_token, make_token, parse_contacts_csv  # noqa: E402


def test_phone_kenyan_formats_become_plus_254():
    for typed in ["0712345678", "0712 345 678", "712345678", "254712345678", "+254712345678"]:
        assert clean_phone(typed) == "+254712345678"
    assert clean_phone("0112345678") == "+254112345678"


def test_phone_other_countries_and_bad_numbers():
    assert clean_phone("+44 7911 123456") == "+447911123456"
    for bad in ["", "12345", "+4479", "07123", "hello"]:
        assert clean_phone(bad) is None


def test_email_is_trimmed_and_lowered():
    assert clean_email("  Jane.Doe@Example.COM ") == "jane.doe@example.com"
    assert clean_email("not-an-email") is None
    assert clean_email(None) is None


def test_token_is_long_repeatable_and_unique_per_ticket():
    token = make_token("ticket-1")
    assert len(token) == 43                      # 256 bits, URL-safe
    assert token == make_token("ticket-1")       # Resend rebuilds the same link
    assert token != make_token("ticket-2")
    assert hash_token(token) != token and len(hash_token(token)) == 64


def test_brevo_csv_semicolons_duplicates_and_bad_rows():
    text = "FIRSTNAME;EMAIL;SMS\nJane Doe;JANE@x.com;254712345678\nNo Email;;0712345678\nJane D;jane@x.com;bad\n"
    contacts, skipped = parse_contacts_csv(text)
    assert contacts == {"jane@x.com": ("Jane D", None)}  # last row wins, bad phone left empty
    assert skipped == 1


def test_brevo_csv_commas_and_missing_columns():
    contacts, _ = parse_contacts_csv("email,firstname\nann@y.org,Ann K\n")
    assert contacts == {"ann@y.org": ("Ann K", None)}
    try:
        parse_contacts_csv("NAME,PHONE\nx,y\n")
        assert False, "should need an EMAIL column"
    except ValueError:
        pass
