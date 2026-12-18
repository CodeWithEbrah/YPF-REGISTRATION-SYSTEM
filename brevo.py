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
    return _call("POST", path, payload, timeout)


def _get(path, timeout=10):
    return _call("GET", path, None, timeout)


def _call(method, path, payload, timeout):
    if not os.environ.get("BREVO_API_KEY"):
        raise BrevoError("BREVO_API_KEY is not set in the environment variables")
    request = urllib.request.Request(
        API + path,
        data=json.dumps(payload).encode() if payload is not None else None,
        method=method,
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


def save_contact(name, email, phone, list_id=None, timeout=10):
    """Create the contact in Brevo, or update it if it already exists (no duplicates)."""
    payload = {"attributes": {"FIRSTNAME": name, "SMS": phone}, "updateEnabled": True}
    if email:
        payload["email"] = email
    if list_id:
        payload["listIds"] = [list_id]
    _post("/contacts", payload, timeout)


def add_to_list(people, list_id, timeout=15):
    """Create or update many contacts and put them on one Brevo list, in ONE request.

    people: list of (email, name, phone). Brevo processes the import in the background;
    a single bad record (e.g. a phone already used by another contact) is skipped, not the whole batch.
    """
    rows = []
    for email, name, phone in people:
        attributes = {"FIRSTNAME": name}
        if phone:
            attributes["SMS"] = phone
        rows.append({"email": email, "attributes": attributes})
    if rows and list_id:
        _post("/contacts/import", {"jsonBody": rows, "listIds": [list_id],
                                   "updateExistingContacts": True, "emptyContactsAttributes": False}, timeout)


def _template_id(template_env_var):
    template_id = os.environ.get(template_env_var, "")
    if not template_id.isdigit():
        raise BrevoError(f"{template_env_var} is not set to a Brevo template number")
    return int(template_id)


def send_template(template_env_var, to_email, to_name, params, timeout=10):
    """Send one transactional email using a template designed in Brevo.

    template_env_var names the environment variable holding the template's number.
    In the template, use {{ params.NAME }}, {{ params.LINK }}, {{ params.EVENT }} etc.
    """
    _post("/smtp/email", {
        "templateId": _template_id(template_env_var),
        "to": [{"email": to_email, "name": to_name}],
        "params": params,
    }, timeout)


def send_template_batch(template_env_var, recipients, timeout=15):
    """Send the same template to many people in ONE request, each with their own params.

    recipients: list of (email, name, params). Brevo accepts up to 1000 per request.
    """
    _post("/smtp/email", {
        "templateId": _template_id(template_env_var),
        "messageVersions": [{"to": [{"email": email, "name": name}], "params": params}
                            for email, name, params in recipients],
    }, timeout)


def senders():
    """The verified senders in Brevo (Senders, Domains & Dedicated IPs): [{id, name, email, active}]."""
    return [s for s in _get("/senders").get("senders", []) if s.get("active", True)]


def contact_lists():
    """Every contact list in Brevo, newest first: [{id, name, count}]."""
    found, offset = [], 0
    while True:
        page = _get(f"/contacts/lists?limit=50&offset={offset}&sort=desc").get("lists") or []
        found += [{"id": l["id"], "name": l["name"],
                   "count": l.get("uniqueSubscribers", l.get("totalSubscribers", 0))} for l in page]
        if len(page) < 50 or offset >= 500:
            return found
        offset += 50


def send_campaign(name, subject, sender, html, list_id, preview_text="", scheduled_at=None):
    """Create an email campaign for one list and send it straight away, or at scheduled_at (a datetime with a
    time zone). What you would do by hand in Brevo.

    Returns the campaign id. Brevo sends in the background and leaves out unsubscribed and blocked contacts.
    A scheduled campaign can be changed or cancelled in Brevo → Campaigns until it goes out.
    """
    payload = {"name": name[:255], "subject": subject, "sender": {"name": sender["name"], "email": sender["email"]},
               "htmlContent": html, "recipients": {"listIds": [list_id]}}
    if preview_text:
        payload["previewText"] = preview_text
    if scheduled_at:
        payload["scheduledAt"] = scheduled_at.isoformat()
    campaign_id = _post("/emailCampaigns", payload, timeout=20)["id"]
    if scheduled_at:
        return campaign_id
    try:
        _post(f"/emailCampaigns/{campaign_id}/sendNow", {}, timeout=20)
    except BrevoError as e:
        raise BrevoError(f"The campaign was created in Brevo (number {campaign_id}) but not sent. {e}") from e
    return campaign_id


def send_html(subject, sender, html, emails, scheduled_at=None, timeout=20):
    """Send the same HTML email to each address separately (nobody sees the others), 1000 per request.

    scheduled_at (a datetime with a time zone, at most 72 hours ahead: Brevo's limit) sends it later.
    """
    for start in range(0, len(emails), 1000):
        payload = {
            "sender": {"name": sender["name"], "email": sender["email"]},
            "subject": subject,
            "htmlContent": html,
            "tags": ["bulk-email"],
            "messageVersions": [{"to": [{"email": e}]} for e in emails[start:start + 1000]],
        }
        if scheduled_at:
            payload["scheduledAt"] = scheduled_at.isoformat()
        _post("/smtp/email", payload, timeout)


def sync_attendee(attendee_id, timeout=4):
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
        save_contact(a["name"], a["email"], a["phone"], a["list_id"], timeout)
    except Exception as e:  # any failure must be recorded, not shown to the guest
        run("update attendees set brevo_sync_error = %s where id = %s", (str(e)[:500], attendee_id))
        return False
    run("update attendees set brevo_synced_at = now(), brevo_sync_error = null where id = %s", (attendee_id,))
    return True


def retry_failed_syncs(limit=50):
    """Try again for attendees not yet in Brevo. Returns (succeeded, tried).

    Random order, so a few records Brevo always refuses can't block the rest; stops early when
    Brevo is unreachable, so the daily job never runs past Vercel's time limit.
    """
    from db import all_rows, one

    ids = [r["id"] for r in all_rows(
        "select id from attendees where brevo_synced_at is null order by random() limit %s", (limit,))]
    succeeded = tried = unreachable_in_a_row = 0
    for attendee_id in ids:
        tried += 1
        if sync_attendee(attendee_id, timeout=3):
            succeeded += 1
            unreachable_in_a_row = 0
            continue
        error = one("select brevo_sync_error from attendees where id = %s", (attendee_id,))["brevo_sync_error"] or ""
        unreachable_in_a_row = unreachable_in_a_row + 1 if error.startswith("Could not reach Brevo") else 0
        if unreachable_in_a_row >= 3:
            break  # Brevo looks down: try again next time
    return succeeded, tried
