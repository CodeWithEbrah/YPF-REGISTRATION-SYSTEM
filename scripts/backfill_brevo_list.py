"""Put everyone who was sent a registration link (registered or not) on a Brevo list.

Run from the project folder:   python scripts/backfill_brevo_list.py 4
Uses DATABASE_URL and BREVO_API_KEY from your .env file. Safe to run again: Brevo updates, never duplicates.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import psycopg  # noqa: E402

from brevo import add_to_list  # noqa: E402
from helpers import load_env_file  # noqa: E402

load_env_file()
if len(sys.argv) != 2 or not sys.argv[1].isdigit():
    sys.exit("Give the Brevo list ID, e.g.: python scripts/backfill_brevo_list.py 4")
list_id = int(sys.argv[1])

with psycopg.connect(os.environ["DATABASE_URL"], prepare_threshold=None) as conn:
    people = conn.execute(
        """select distinct on (t.email) t.email, t.name, coalesce(a.phone, c.phone)
             from tickets t
             join events e on e.id = t.event_id and e.active
             left join contacts c on c.email = t.email
             left join attendees a on a.id = t.attendee_id
            where t.link_sent_at is not null and t.email is not null"""
    ).fetchall()

for start in range(0, len(people), 1000):  # keep each import request a sensible size
    add_to_list(people[start:start + 1000], list_id, timeout=30)
print(f"Sent {len(people)} contacts to Brevo list {list_id}. Brevo finishes the import in a minute or two.")
