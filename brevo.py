"""Talking to Brevo: saving contacts and sending template emails.

Every function raises BrevoError with a readable message when Brevo refuses or cannot be reached,
so callers can decide whether to show, log or ignore the failure.
"""
import json
import os
import urllib.error
import urllib.request

API = "https://api.brevo.com/v3"


class BrevoError(Exception):
    pass


def _post(path, payload, timeout=10):
    if not os.environ.get("BREVO_API_KEY"):
        raise BrevoError("BREVO_API_KEY is not set in the environment variables")
    request = urllib.request.Request(
        API + path,
        data=json.dumps(payload).encode(),
        method="POST",
        headers={
            "api-key": os.environ["BREVO_API_KEY"],
            "user-agent": "ypf-events/1.0",  # Brevo's firewall blocks some requests with Python's default user agent
            "content-type": "application/json",
            "accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read()
            return json.loads(body) if body else {}
    except urllib.error.HTTPError as e:
        raise BrevoError(f"Brevo said {e.code}: {e.read().decode(errors='replace')[:300]}") from e
    except (urllib.error.URLError, OSError, ValueError) as e:  # network drops, timeouts, a garbled reply
        raise BrevoError(f"Could not reach Brevo: {e}") from e


def save_contact(name, email, phone, list_id=None):
    """Create the contact in Brevo, or update it if it already exists (no duplicates)."""
    payload = {"attributes": {"FIRSTNAME": name, "SMS": phone}, "updateEnabled": True}
    if email:
        payload["email"] = email
    if list_id:
        payload["listIds"] = [list_id]
    _post("/contacts", payload)


def send_template(template_env_var, to_email, to_name, params, timeout=10):
    """Send one transactional email using a template designed in Brevo.

    template_env_var names the environment variable holding the template's number.
    In the template, use {{ params.NAME }}, {{ params.LINK }}, {{ params.EVENT }} etc.
    """
    template_id = os.environ.get(template_env_var, "")
    if not template_id.isdigit():
        raise BrevoError(f"{template_env_var} is not set to a Brevo template number")
    _post("/smtp/email", {
        "templateId": int(template_id),
        "to": [{"email": to_email, "name": to_name}],
        "params": params,
    }, timeout)


def sync_attendee(attendee_id):
    """Send one attendee to Brevo and record the result. Returns True on success.

    Never raises: a guest's registration must succeed even when Brevo is down.
    Failed syncs keep brevo_synced_at empty and are retried by the admin button and the daily job.
    """
    from db import one, run  # imported here so this file can be used without a database

    a = one(
        """select a.*,
                  (select e.brevo_list_id from tickets t join events e on e.id = t.event_id
                    where t.attendee_id = a.id order by t.registered_at desc limit 1) as list_id
             from attendees a where a.id = %s""",
        (attendee_id,),
    )
    try:
        save_contact(a["name"], a["email"], a["phone"], a["list_id"])
    except Exception as e:  # any failure must be recorded, not shown to the guest
        run("update attendees set brevo_sync_error = %s where id = %s", (str(e)[:500], attendee_id))
        return False
    run("update attendees set brevo_synced_at = now(), brevo_sync_error = null where id = %s", (attendee_id,))
    return True


def retry_failed_syncs(limit=50):
    """Try again for attendees not yet in Brevo. Returns (succeeded, tried)."""
    from db import all_rows

    ids = [r["id"] for r in all_rows("select id from attendees where brevo_synced_at is null order by id limit %s", (limit,))]
    return sum(sync_attendee(i) for i in ids), len(ids)
