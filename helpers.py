"""Small helpers: cleaning phone numbers and emails, link tokens, and East Africa Time."""
import base64
import csv
import hashlib
import hmac
import io
import os
import re
from zoneinfo import ZoneInfo

import phonenumbers

EAT = ZoneInfo("Africa/Nairobi")
EMAIL_RE = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


def clean_email(value):
    """Trim and lower-case an email. Returns None if it does not look like an email."""
    value = (value or "").strip().lower()
    return value if EMAIL_RE.fullmatch(value) and len(value) <= 254 else None


def clean_phone(value):
    """Return the number in international format (+254712345678), or None if it is not a real number.

    Kenyan numbers may be typed locally (0712 345 678, 712345678, 254712345678).
    Numbers from other countries must start with + and the country code.
    """
    try:
        number = phonenumbers.parse(value or "", "KE")
    except phonenumbers.NumberParseException:
        return None
    if not phonenumbers.is_valid_number(number):
        return None
    return phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.E164)


def make_token(ticket_id):
    """The secret part of a guest's link. 256-bit, unguessable without TOKEN_SECRET.

    It is calculated from the ticket id, so Resend can rebuild the exact same link
    while the database only ever stores its hash.
    """
    digest = hmac.new(os.environ["TOKEN_SECRET"].encode(), str(ticket_id).encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def hash_token(token):
    return hashlib.sha256(token.encode()).hexdigest()


def registration_link(ticket_id):
    return f"{os.environ['BASE_URL'].rstrip('/')}/register/{make_token(ticket_id)}"


def like_pattern(text):
    """Turn search text into a safe SQL ILIKE pattern that matches it anywhere (partial matches)."""
    return "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def eat(when, fmt="%d %b %Y, %I:%M %p"):
    """Format a stored (UTC) time in East Africa Time. Empty string if there is no time."""
    return when.astimezone(EAT).strftime(fmt) if when else ""


def parse_contacts_csv(text):
    """Read a Brevo contacts export. Returns ({email: (name, phone)}, number_of_skipped_rows).

    Needs an EMAIL column; FIRSTNAME (full name) and SMS (phone) are used when present.
    Rows without a valid email are skipped. Phone numbers that are not valid are left empty.
    """
    first_line = text.split("\n", 1)[0]
    reader = csv.DictReader(io.StringIO(text), delimiter=";" if first_line.count(";") > first_line.count(",") else ",")
    columns = {(h or "").strip().upper(): h for h in reader.fieldnames or []}
    if "EMAIL" not in columns:
        raise ValueError("The file has no EMAIL column. Export the contacts from Brevo as CSV and upload that file.")
    name_col, phone_col = columns.get("FIRSTNAME"), columns.get("SMS")
    contacts, skipped = {}, 0
    for row in reader:
        email = clean_email(row.get(columns["EMAIL"]))
        if not email:
            skipped += 1
            continue
        name = (row.get(name_col) or "").strip() if name_col else ""
        phone = clean_phone(row.get(phone_col) or "") if phone_col else None
        contacts[email] = (name, phone)  # a repeated email keeps its last row
    return contacts, skipped


def load_env_file(path=os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")):
    """Local development only: read KEY=value lines from .env. On Vercel there is no .env file."""
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            key, sep, value = line.strip().partition("=")
            if sep and not key.startswith("#"):
                os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


def message(title, text, status=200, ok=None):
    """A simple friendly page with a heading and one paragraph. ok=True shows a tick, otherwise a notice icon."""
    from flask import render_template

    return render_template("message.html", title=title, text=text, ok=status < 400 if ok is None else ok), status
