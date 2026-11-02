"""Admin pages: contacts import, sending links, the guest status list and events."""
import csv
import io
import uuid
from datetime import date, datetime

from flask import Blueprint, Response, abort, flash, jsonify, redirect, render_template, request, session, url_for
from werkzeug.security import generate_password_hash

from auth import login_required
from brevo import BrevoError, retry_failed_syncs, send_template
from db import all_rows, get_db, one, run
from helpers import EAT, clean_email, eat, hash_token, like_pattern, make_token, parse_contacts_csv, registration_link

bp = Blueprint("admin", __name__, url_prefix="/admin")

STATUSES = {"link_sent": "Waiting to register", "registered": "Registered", "checked_in": "Checked in"}


def active_event():
    return one("select * from events where active")


def ticket_counts(event_id):
    return one(
        """select count(*) as total,
                  count(*) filter (where link_sent_at is not null) as links_sent,
                  count(*) filter (where status = 'link_sent') as waiting,
                  count(*) filter (where status = 'registered') as registered,
                  count(*) filter (where status = 'checked_in') as checked_in,
                  count(*) filter (where link_sent_at is null and status = 'link_sent') as not_emailed
             from tickets where event_id = %s""",
        (event_id,),
    )


@bp.route("/")
@login_required("admin")
def home():
    """Dashboard: totals, progress, latest registrations and anything that needs attention."""
    event = active_event()
    counts, latest = None, []
    if event:
        counts = ticket_counts(event["id"])
        latest = all_rows(
            """select coalesce(a.name, t.name) as name, t.status, t.registered_at
                 from tickets t left join attendees a on a.id = t.attendee_id
                where t.event_id = %s and t.registered_at is not null
                order by t.registered_at desc limit 6""",
            (event["id"],),
        )
    failed_syncs = all_rows(
        "select name, email, brevo_sync_error from attendees where brevo_synced_at is null order by id"
    )
    return render_template("dashboard.html", event=event, counts=counts, latest=latest,
                           failed_syncs=failed_syncs, statuses=STATUSES)


@bp.route("/send")
@login_required("admin")
def send_page():
    return render_template("send.html", event=active_event())


@bp.route("/guests")
@login_required("admin")
def guests():
    event = active_event()
    status = request.args.get("status", "")
    tickets, counts = [], None
    if event:
        tickets = all_rows(
            """select * from tickets where event_id = %s and (%s = '' or status = %s)
                order by created_at desc""",
            (event["id"], status, status),
        )
        counts = ticket_counts(event["id"])
    return render_template("guests.html", event=event, tickets=tickets, counts=counts, status=status,
                           statuses=STATUSES)


@bp.route("/contacts/search")
@login_required("admin")
def search_contacts():
    """Type-ahead search by part of a name or email. Also says if the person already has a ticket."""
    q = request.args.get("q", "").strip()
    if len(q) < 2:
        return jsonify([])
    like = like_pattern(q)
    rows = all_rows(
        """select c.id, c.name, c.phone, c.email, t.status, t.link_sent_at
             from contacts c
             left join tickets t on t.email = c.email and t.event_id = (select id from events where active)
            where c.name ilike %s or c.email ilike %s
            order by c.name limit 20""",
        (like, like),
    )
    return jsonify([
        {
            "id": r["id"], "name": r["name"], "phone": r["phone"] or "", "email": r["email"],
            "ticket": (STATUSES[r["status"]] + (f" (link sent {eat(r['link_sent_at'], '%d %b')})" if r["link_sent_at"] else ""))
                      if r["status"] else "",
        }
        for r in rows
    ])


@bp.route("/tickets/send", methods=["POST"])
@login_required("admin")
def send_links():
    """Send links to one contact (the row's button) or every ticked contact (bulk button)."""
    event = active_event()
    if not event:
        flash("There is no active event. Create one on the Events page first.", "error")
        return redirect(url_for("admin.send_page"))
    ids = [request.form["only"]] if request.form.get("only") else request.form.getlist("contact_id")
    contacts = all_rows("select name, email from contacts where id = any(%s)", ([int(i) for i in ids if i.isdigit()],))
    if not contacts:
        flash("Nobody was selected.", "error")
    for c in contacts:
        flash(*create_ticket_and_send(event, c["name"] or c["email"], c["email"]))
    return redirect(url_for("admin.send_page"))


@bp.route("/tickets/manual", methods=["POST"])
@login_required("admin")
def send_manual():
    """For a paid guest who is not in the contacts copy."""
    event = active_event()
    name = " ".join(request.form.get("name", "").split())
    email = clean_email(request.form.get("email"))
    if not event:
        flash("There is no active event. Create one on the Events page first.", "error")
    elif not name or not email:
        flash("Please type the guest's full name and a valid email address.", "error")
    else:
        flash(*create_ticket_and_send(event, name, email))
    return redirect(url_for("admin.send_page"))


@bp.route("/tickets/<uuid:ticket_id>/resend", methods=["POST"])
@login_required("admin")
def resend(ticket_id):
    ticket = one("select * from tickets where id = %s", (ticket_id,)) or abort(404)
    if ticket["registered_at"]:
        flash(f"{ticket['name']} has already registered, so the link is used up.", "warning")
    else:
        event = one("select * from events where id = %s", (ticket["event_id"],))
        flash(*email_link(ticket_id, ticket["name"], ticket["email"], event))
    return redirect(request.referrer or url_for("admin.guests"))


def create_ticket_and_send(event, name, email):
    """Create a ticket (unless this email already has one for the event) and email the link.

    Returns (message, category) ready for flash().
    """
    ticket_id = uuid.uuid4()
    created = one(
        """insert into tickets (id, event_id, name, email, token_hash) values (%s, %s, %s, %s, %s)
           on conflict (event_id, email) do nothing returning id""",
        (ticket_id, event["id"], name, email, hash_token(make_token(ticket_id))),
    )
    if not created:
        return (f"{name} ({email}) already has a link for this event. Nothing new was created. "
                "Use Resend on the Guest list page if they need the email again.", "warning")
    return email_link(ticket_id, name, email, event)


def email_link(ticket_id, name, email, event):
    """Email the (same) personal link through the Brevo template. Returns (message, category)."""
    try:
        send_template("BREVO_LINK_TEMPLATE_ID", email, name, {
            "NAME": name,
            "LINK": registration_link(ticket_id),
            "EVENT": event["name"],
            "DATE": event["date"].strftime("%A %d %B %Y"),
            "VENUE": event["venue"],
        })
    except BrevoError as e:
        return (f"The email to {name} ({email}) could not be sent: {e}. "
                "The ticket is saved; press Resend on the Guest list page to try again.", "error")
    run("update tickets set link_sent_at = now() where id = %s", (ticket_id,))
    return f"Link sent to {name} ({email}).", "success"


@bp.route("/sync/retry", methods=["POST"])
@login_required("admin")
def retry_syncs():
    ok, tried = retry_failed_syncs()
    flash(f"Brevo sync: {ok} of {tried} succeeded.", "success" if ok == tried else "warning")
    return redirect(url_for("admin.home"))


@bp.route("/contacts/import", methods=["GET", "POST"])
@login_required("admin")
def import_contacts():
    if request.method == "POST":
        upload = request.files.get("file")
        if not upload or not upload.filename:
            flash("Please choose the CSV file first.", "error")
            return redirect(url_for("admin.import_contacts"))
        try:
            contacts, skipped = parse_contacts_csv(upload.read().decode("utf-8-sig", errors="replace"))
        except (ValueError, UnicodeError) as e:
            flash(str(e), "error")
            return redirect(url_for("admin.import_contacts"))
        emails = list(contacts)
        # One statement for the whole file: new emails are added, existing ones updated, never duplicated.
        rows = all_rows(
            """insert into contacts (email, name, phone)
               select * from unnest(%s::text[], %s::text[], %s::text[])
               on conflict (email) do update
                  set name = coalesce(nullif(excluded.name, ''), contacts.name),
                      phone = coalesce(excluded.phone, contacts.phone),
                      updated_at = now()
               returning (xmax = 0) as added""",
            (emails, [contacts[e][0] for e in emails], [contacts[e][1] for e in emails]),
        ) if emails else []
        added = sum(r["added"] for r in rows)
        flash(f"Import finished: {added} new contacts, {len(rows) - added} updated, "
              f"{skipped} rows skipped (no valid email).", "success")
        return redirect(url_for("admin.import_contacts"))
    total = one("select count(*) as n, max(updated_at) as last from contacts")
    return render_template("import.html", total=total)


def guest_list(event_id):
    """Every ticket of an event with the guest's latest details, sorted by name. Used by the export and print pages."""
    return all_rows(
        """select coalesce(a.name, t.name) as name, coalesce(t.email, a.email) as email, a.phone, t.status,
                  t.link_sent_at, t.registered_at, t.checked_in_at, t.checked_in_by, t.welcome_sent_at
             from tickets t left join attendees a on a.id = t.attendee_id
            where t.event_id = %s
            order by lower(coalesce(a.name, t.name))""",
        (event_id,),
    )


def spreadsheet_safe(value):
    """Stop spreadsheet programs from treating a cell like '=...' or '+254...' as a formula."""
    value = "" if value is None else str(value)
    return "'" + value if value[:1] in ("=", "+", "-", "@") else value


@bp.route("/export.csv")
@login_required("admin")
def export_csv():
    event = active_event() or abort(404)
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["Name", "Email", "Phone", "Status", "Link emailed (EAT)", "Registered (EAT)",
                     "Checked in (EAT)", "Checked in by", "Welcome email sent (EAT)"])
    for g in guest_list(event["id"]):
        writer.writerow([spreadsheet_safe(v) for v in (
            g["name"], g["email"], g["phone"], STATUSES[g["status"]], eat(g["link_sent_at"]), eat(g["registered_at"]),
            eat(g["checked_in_at"]), g["checked_in_by"], eat(g["welcome_sent_at"]),
        )])
    filename = f"guests-{event['date']:%Y-%m-%d}-exported-{datetime.now(EAT):%Y%m%d-%H%M}.csv"
    # The leading ﻿ lets Excel read names with accents correctly.
    return Response("﻿" + out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@bp.route("/print")
@login_required("admin")
def print_list():
    """Paper backup for the gate in case the internet fails at the venue."""
    event = active_event() or abort(404)
    return render_template("print.html", event=event, guests=guest_list(event["id"]),
                           statuses=STATUSES, printed_at=datetime.now(EAT))


@bp.route("/audit")
@login_required("admin")
def audit():
    event = active_event() or abort(404)
    rows = all_rows(
        """select l.action, l.staff_user, l.timestamp, t.name
             from checkin_log l join tickets t on t.id = l.ticket_id
            where t.event_id = %s
            order by l.timestamp desc limit 1000""",
        (event["id"],),
    )
    return render_template("audit.html", event=event, rows=rows)


@bp.route("/users", methods=["GET", "POST"])
@login_required("admin")
def users():
    """Create staff/admin accounts, switch them on or off, and set new passwords."""
    if request.method == "POST":
        action = request.form.get("action")
        user_id = request.form.get("user_id", "")
        password = request.form.get("password", "")
        if action in ("create", "password") and len(password) < 10:
            flash("The password must be at least 10 characters.", "error")
        elif action == "create":
            name = " ".join(request.form.get("name", "").split())
            email = clean_email(request.form.get("email"))
            role = request.form.get("role")
            if not name or not email or role not in ("admin", "staff"):
                flash("Please give a name, a valid email and a role.", "error")
            elif one("""insert into users (name, email, password_hash, role) values (%s, %s, %s, %s)
                        on conflict (email) do nothing returning id""",
                     (name, email, generate_password_hash(password), role)):
                flash(f"Account created for {name}. Give them the email and password in person.", "success")
            else:
                flash("An account with this email already exists. Use 'Set password' on it instead.", "error")
        elif action == "toggle":
            if user_id == str(session["user_id"]):
                flash("You cannot switch off your own account.", "error")
            else:
                run("update users set active = not active where id = %s", (user_id,))
                flash("Account updated.", "success")
        elif action == "password":
            run("update users set password_hash = %s where id = %s", (generate_password_hash(password), user_id))
            flash("New password saved.", "success")
        return redirect(url_for("admin.users"))
    rows = all_rows("select id, name, email, role, active, created_at from users order by role, name")
    return render_template("users.html", users=rows)


@bp.route("/events", methods=["GET", "POST"])
@login_required("admin")
def events():
    if request.method == "POST":
        action = request.form.get("action")
        if action == "create":
            name = request.form.get("name", "").strip()
            try:
                event_date = date.fromisoformat(request.form.get("date", ""))
            except ValueError:
                event_date = None
            list_id = request.form.get("brevo_list_id", "").strip()
            if not name or not event_date or (list_id and not list_id.isdigit()):
                flash("Please give the event a name and a date. The Brevo list ID must be a number (or empty).", "error")
            else:
                run(
                    "insert into events (name, date, venue, is_test, brevo_list_id) values (%s, %s, %s, %s, %s)",
                    (name, event_date, request.form.get("venue", "").strip(),
                     bool(request.form.get("is_test")), int(list_id) if list_id else None),
                )
                flash(f"Event '{name}' created. Press 'Make active' to open it.", "success")
        elif action == "activate":
            with get_db().transaction():
                run("update events set active = false where active")
                run("update events set active = true where id = %s", (request.form.get("event_id"),))
            flash("Active event changed. Links for other events stop working until they are active again.", "success")
        elif action == "set_list":
            list_id = request.form.get("brevo_list_id", "").strip()
            if list_id and not list_id.isdigit():
                flash("The Brevo list ID must be a number.", "error")
            else:
                run("update events set brevo_list_id = %s where id = %s",
                    (int(list_id) if list_id else None, request.form.get("event_id")))
                flash("Brevo list saved.", "success")
        return redirect(url_for("admin.events"))
    rows = all_rows(
        "select e.*, (select count(*) from tickets t where t.event_id = e.id) as tickets from events e order by date desc"
    )
    return render_template("events.html", events=rows)
