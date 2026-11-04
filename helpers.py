"""Small helpers: cleaning phone numbers and emails, link tokens, and East Africa Time."""
import base64
import csv
import hashlib
import hmac
import io
import os
import re
import secrets
import unicodedata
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


# A person's name for a poster: words of letters (any language) joined by a space or hyphen. After its first letter a
# word may hold apostrophes of any kind phones type (O'Brien, Ng’ang’a). A full stop may only end a word
# (initials like "J. Kamau"), so "evil.com" and other links never match.
_NAME_WORD = r"[^\W\d_](?:[^\W\d_]|['’‘ʼ])*\.?"  # [^\W\d_] is "a letter"
POSTER_NAME_RE = re.compile(rf"{_NAME_WORD}(?:[ -]{_NAME_WORD})*")


def clean_poster_name(value):
    """Tidy spaces and return the name, or None if it is not a plain name of at most 32 characters."""
    value = " ".join(unicodedata.normalize("NFC", value or "").split())
    return value if len(value) <= 32 and POSTER_NAME_RE.fullmatch(value) else None


QUESTION_MAX = 300
# Web addresses in any common form: these never appear on the big screen.
LINK_RE = re.compile(r"https?:|www\.|\b[\w-]+\.(?:com|net|org|info|io|co|ke|me|ly|app|link|site|xyz|biz|online|top|gl|be|tk)\b",
                     re.IGNORECASE)


def clean_question(value):
    """Tidy a Q&A question. Returns (text, problem): control characters removed, at most two line breaks in a row."""
    text = "".join(ch for ch in unicodedata.normalize("NFC", value or "")
                   if ch == "\n" or unicodedata.category(ch)[0] != "C")
    text = re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+", " ", text)).strip()
    if len(text) > QUESTION_MAX:
        return None, f"Please keep your question under {QUESTION_MAX} characters."
    if LINK_RE.search(text):
        return None, "Links are not allowed. Please type your question only."
    return text, None


def image_type(data):
    """The mime type of a JPG or PNG judged by its first bytes (not the file name), or None for anything else."""
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    return None


def long_date(day):
    """Saturday, 5th December 2026"""
    suffix = "th" if 10 < day.day % 100 < 14 else {1: "st", 2: "nd", 3: "rd"}.get(day.day % 10, "th")
    return f"{day:%A}, {day.day}{suffix} {day:%B %Y}"


def poster_caption(event):
    """The suggested post text for an event's poster when the admin has not written one."""
    venue = f"\n📍 {event['venue']}" if event["venue"] else ""
    return f"I’ll be attending {event['name']} 🎉\n\n📅 {long_date(event['date'])}{venue}"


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


def one_time_code():
    """A short code like K7P2-M9QX for a new or reset account (no look-alike letters such as O/0, I/1)."""
    alphabet = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
    code = "".join(secrets.choice(alphabet) for _ in range(8))
    return f"{code[:4]}-{code[4:]}"


def mask_phone(phone):
    """Show only the last 3 digits, e.g. •••• 678 (for staff)."""
    return f"•••• {phone[-3:]}" if phone else ""


def like_pattern(text):
    """Turn search text into a safe SQL ILIKE pattern that matches it anywhere (partial matches)."""
    return "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def eat(when, fmt="%d %b %Y, %I:%M %p"):
    """Format a stored (UTC) time in East Africa Time. Empty string if there is no time."""
    return when.astimezone(EAT).strftime(fmt) if when else ""


# Accepted column headings (any capitalisation). The first one found is used.
MEMBER_COLUMNS = {
    "email": ["EMAIL", "E-MAIL", "EMAIL ADDRESS"],
    "name": ["FIRSTNAME", "FIRST NAME", "NAME", "FULL NAME", "FULLNAME"],
    "lastname": ["LASTNAME", "LAST NAME", "SURNAME"],
    "phone": ["SMS", "PHONE", "PHONE NUMBER", "MOBILE", "WHATSAPP"],
    "profession": ["PROFESSION", "OCCUPATION", "JOB", "JOB TITLE"],
}


MAX_IMPORT_ROWS = 50_000


def parse_members_file(data, filename):
    """Read a members file (Brevo CSV export or an Excel .xlsx sheet).

    Returns ({email: {"name", "phone", "profession"}}, number_of_skipped_rows).
    Needs an EMAIL column; name, phone (SMS) and profession are used when present.
    Rows without a valid email are skipped. Phone numbers that are not valid are left empty.
    """
    if filename.lower().endswith(".xlsx"):
        from openpyxl import load_workbook  # loaded only when needed: it is a large library

        try:
            sheet = load_workbook(io.BytesIO(data), read_only=True, data_only=True).worksheets[0]
        except Exception as e:  # not a real Excel file, or a damaged one
            raise ValueError("This Excel file could not be opened. Save it again as .xlsx and try once more.") from e
        # Fixed limits: a tiny but hostile file can claim millions of rows and columns and exhaust memory.
        rows = [["" if v is None else str(int(v)) if isinstance(v, float) and v.is_integer() else str(v) for v in row]
                for row in sheet.iter_rows(max_row=MAX_IMPORT_ROWS, max_col=30, values_only=True)]
        rows = [r for r in rows if any(cell.strip() for cell in r)]  # drop empty rows
    else:
        text = data.decode("utf-8-sig", errors="replace")
        first_line = text.split("\n", 1)[0]
        try:
            rows = list(csv.reader(io.StringIO(text), delimiter=";" if first_line.count(";") > first_line.count(",") else ","))
        except csv.Error as e:
            raise ValueError("This CSV file could not be read. Export it again from Brevo or Excel and try once more.") from e
        rows = rows[:MAX_IMPORT_ROWS]
    if not rows:
        raise ValueError("The file is empty.")

    headings = [h.strip().upper() for h in rows[0]]
    col = {key: next((headings.index(n) for n in names if n in headings), None) for key, names in MEMBER_COLUMNS.items()}
    if col["email"] is None:
        raise ValueError("The file has no EMAIL column. The columns found were: " + ", ".join(h for h in headings if h))

    def cell(row, key):
        i = col[key]
        return row[i].strip() if i is not None and i < len(row) else ""

    members, skipped = {}, 0
    for row in rows[1:]:
        email = clean_email(cell(row, "email"))
        if not email:
            skipped += 1
            continue
        members[email] = {  # a repeated email keeps its last row
            "name": " ".join(f"{cell(row, 'name')} {cell(row, 'lastname')}".split()),
            "phone": clean_phone(cell(row, "phone")) if cell(row, "phone") else None,
            "profession": cell(row, "profession")[:120] or None,
        }
    return members, skipped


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
