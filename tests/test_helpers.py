"""Quick checks for the cleaning and token helpers. Run: python -m pytest"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("TOKEN_SECRET", "test-secret")

from datetime import date  # noqa: E402

from helpers import (clean_email, clean_phone, clean_poster_name, clean_question, hash_token, image_type,  # noqa: E402
                     long_date, make_token, mask_phone, one_time_code, parse_members_file)


def test_question_is_tidied_and_links_refused():
    assert clean_question("  How   do I\x00 join?\n\n\n\nThanks ") == ("How do I join?\n\nThanks", None)
    assert clean_question("What is the plan for 2027, e.g. mentoring?")[1] is None
    for bad in ["see http://x.co", "visit www.evil.org", "go to evil.com now", "bit.ly/abc", "HTTPS://A.B"]:
        assert clean_question(bad)[0] is None, bad
    assert clean_question("x" * 301)[0] is None


def test_poster_name_allows_real_names_only():
    for good in ["Jane Wanjiku", "O'Brien", "Mary-Jane Achieng", "J. Kamau", "Zoë Müller", "Ng’ang’a", "Ng‘ang‘a",
                 "O'", "D'Angelo O'Neil", "Wanjiku'"]:
        assert clean_poster_name(good) == good
    assert clean_poster_name("  Jane   Doe ") == "Jane Doe"
    for bad in ["", "'Brien", "evil.com", "evil'.com", "http://x.co", "www.site.org", "<script>", "Jane2", "a@b", "Jane  .", "x" * 33,
                "javascript:alert(1)", "Jane_Doe", "Jane/../etc"]:
        assert clean_poster_name(bad) is None, bad


def test_image_type_checks_bytes_not_names():
    assert image_type(b"\xff\xd8\xff\xe0rest") == "image/jpeg"
    assert image_type(b"\x89PNG\r\n\x1a\nrest") == "image/png"
    assert image_type(b"<svg onload=alert(1)>") is None
    assert image_type(b"GIF89a") is None


def test_long_date_has_ordinal_suffix():
    assert long_date(date(2026, 12, 5)) == "Saturday, 5th December 2026"
    assert long_date(date(2026, 12, 1)).endswith("1st December 2026")
    assert long_date(date(2026, 12, 12)).endswith("12th December 2026")
    assert long_date(date(2026, 12, 22)).endswith("22nd December 2026")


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
    text = b"FIRSTNAME;EMAIL;SMS\nJane Doe;JANE@x.com;254712345678\nNo Email;;0712345678\nJane D;jane@x.com;bad\n"
    members, skipped = parse_members_file(text, "export.csv")
    assert members == {"jane@x.com": {"name": "Jane D", "phone": None, "profession": None}}  # last row wins
    assert skipped == 1


def test_csv_commas_and_missing_email_column():
    members, _ = parse_members_file(b"email,firstname\nann@y.org,Ann K\n", "a.csv")
    assert members == {"ann@y.org": {"name": "Ann K", "phone": None, "profession": None}}
    try:
        parse_members_file(b"NAME,PHONE\nx,y\n", "a.csv")
        assert False, "should need an EMAIL column"
    except ValueError as e:
        assert "NAME, PHONE" in str(e)  # tells the user which columns it did find


def test_excel_with_profession_and_number_cells():
    from io import BytesIO
    from openpyxl import Workbook

    book = Workbook()
    sheet = book.active
    sheet.append(["Firstname", "Email", "SMS", "Profession"])
    sheet.append(["Amina Odhiambo", "Amina@Example.com", 254712345678, "Civil Engineer"])  # phone stored as a number
    sheet.append([None, None, None, None])                                               # empty row
    sheet.append(["No Phone", "np@example.com", None, ""])
    data = BytesIO()
    book.save(data)
    members, skipped = parse_members_file(data.getvalue(), "Members.XLSX")
    assert members == {
        "amina@example.com": {"name": "Amina Odhiambo", "phone": "+254712345678", "profession": "Civil Engineer"},
        "np@example.com": {"name": "No Phone", "phone": None, "profession": None},
    }
    assert skipped == 0


def test_bad_excel_file_gives_a_clear_message():
    try:
        parse_members_file(b"not really excel", "x.xlsx")
        assert False
    except ValueError as e:
        assert "could not be opened" in str(e)


def test_hostile_files_are_refused_or_limited():
    import re
    import time
    import zipfile
    from io import BytesIO
    from openpyxl import Workbook

    # A CSV field larger than Python's csv limit gives a clear message instead of a crash.
    try:
        parse_members_file(b'EMAIL,NAME\na@b.co,"' + b"x" * 200_000 + b'"\n', "big.csv")
        assert False
    except ValueError as e:
        assert "could not be read" in str(e)

    # A tiny .xlsx that claims to be 16,384 columns x 1,048,576 rows must not exhaust memory.
    book = Workbook()
    book.active.append(["EMAIL", "NAME"])
    book.active.append(["a@b.co", "A"])
    plain = BytesIO()
    book.save(plain)
    hostile = BytesIO()
    with zipfile.ZipFile(plain) as src, zipfile.ZipFile(hostile, "w", zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            data = src.read(item)
            if item.filename == "xl/worksheets/sheet1.xml":
                data = re.sub(rb'<dimension ref="[^"]*"\s*/>', b'<dimension ref="A1:XFD1048576"/>', data)
                # one cell in the very last row and column: without limits that means 17 billion cells
                data = data.replace(b"</sheetData>", b'<row r="1048576"><c r="XFD1048576" t="inlineStr">'
                                                     b"<is><t>x</t></is></c></row></sheetData>")
                assert b"XFD1048576" in data, data[:300]
            dst.writestr(item, data)
    start = time.time()
    members, _ = parse_members_file(hostile.getvalue(), "hostile.xlsx")
    assert members == {"a@b.co": {"name": "A", "phone": None, "profession": None}}
    assert time.time() - start < 20


def test_one_time_code_and_phone_mask():
    code = one_time_code()
    assert len(code) == 9 and code[4] == "-" and not set(code) & set("O0I1L")
    assert one_time_code() != code
    assert mask_phone("+254712345678") == "•••• 678" and mask_phone(None) == ""
