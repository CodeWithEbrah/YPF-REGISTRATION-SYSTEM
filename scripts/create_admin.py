"""Create a login account (or reset its password) from your own computer.

Run from the project folder:   python scripts/create_admin.py
It reads DATABASE_URL from your .env file. If the email already exists, its name, role and password are replaced.
"""
import getpass
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import psycopg  # noqa: E402
from werkzeug.security import generate_password_hash  # noqa: E402

from helpers import clean_email, load_env_file  # noqa: E402

load_env_file()
if not os.environ.get("DATABASE_URL"):
    sys.exit("DATABASE_URL is missing. Put it in the .env file first (see .env.example).")

name = input("Full name: ").strip()
email = clean_email(input("Email: "))
role = input("Role, admin or staff [admin]: ").strip().lower() or "admin"
if not name or not email or role not in ("admin", "staff"):
    sys.exit("Please give a name, a valid email and the role admin or staff.")

password = getpass.getpass("Password (at least 10 characters, typing is hidden): ")
if len(password) < 10:
    sys.exit("The password must be at least 10 characters.")
if getpass.getpass("Type the password again: ") != password:
    sys.exit("The two passwords are different. Nothing was saved.")

with psycopg.connect(os.environ["DATABASE_URL"], prepare_threshold=None) as conn:
    conn.execute(
        """insert into users (name, email, password_hash, role) values (%s, %s, %s, %s)
           on conflict (email) do update
              set name = excluded.name, password_hash = excluded.password_hash, role = excluded.role, active = true""",
        (name, email, generate_password_hash(password), role),
    )
print(f"Done. {name} ({email}) can now log in as {role}.")
