"""Dashboard, sending links and the guest list (admins and staff), plus admin-only pages:
contacts import, events, staff accounts and reports."""
import csv
import io
import json
import os
import secrets
import uuid
from datetime import date, datetime, timedelta

import psycopg
import segno
from flask import (Blueprint, Response, abort, current_app, flash, jsonify, redirect, render_template, request, session,
                   url_for)
from werkzeug.security import generate_password_hash

from auth import login_required, safe_next
from brevo import BrevoError, add_to_list, retry_failed_syncs, send_template, send_template_batch
from db import all_rows, get_db, one, run
from helpers import (EAT, clean_email, clean_phone, eat, hash_token, image_type, like_pattern, long_date, make_token,
                     mask_phone, one_time_code, parse_members_file, poster_caption, registration_link)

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
@login_required()
def home():
    """Dashboard for everyone. Staff see the event figures; admins also see system health and staff activity."""
    event = active_event()
    is_admin = session["role"] == "admin"
    data = {"counts": None, "latest": [], "daily": [], "arrivals": [], "staff": [], "avg_hours": None, "failed_syncs": [],
            "daily_chart": None, "arrivals_chart": None}
    if event:
        data.update(event_analytics(event["id"], is_admin))
    if is_admin:
        data["failed_syncs"] = all_rows(
            "select name, email, brevo_sync_error from attendees where brevo_synced_at is null order by id"
        )
    return render_template("dashboard.html", event=event, statuses=STATUSES, is_admin=is_admin, **data)


def event_analytics(event_id, is_admin):
    """Figures for the dashboard charts. All days and times are East Africa Time."""
    data = {"counts": ticket_counts(event_id), "arrivals": []}  # stays empty until the first check-in
    data["latest"] = all_rows(
        """select coalesce(a.name, t.name) as name, t.status, t.registered_at
             from tickets t left join attendees a on a.id = t.attendee_id
            where t.event_id = %s and t.registered_at is not null
            order by t.registered_at desc limit 6""",
        (event_id,),
    )
    # Links sent and registrations per day, last 14 days.
    data["daily"] = all_rows(
        """select d::date as day,
                  count(t.id) filter (where (t.registered_at at time zone 'Africa/Nairobi')::date = d::date) as registered,
                  count(t.id) filter (where (t.link_sent_at at time zone 'Africa/Nairobi')::date = d::date) as sent
             from generate_series((now() at time zone 'Africa/Nairobi')::date - 13,
                                  (now() at time zone 'Africa/Nairobi')::date, interval '1 day') d
             left join tickets t on t.event_id = %s
                  and ((t.registered_at at time zone 'Africa/Nairobi')::date = d::date
                    or (t.link_sent_at at time zone 'Africa/Nairobi')::date = d::date)
            group by d order by d""",
        (event_id,),
    )
    # Check-ins per half hour, with empty half hours filled in (last 24 shown).
    slots = all_rows(
        """select date_bin('30 minutes', checked_in_at, timestamptz '2000-01-01') as slot, count(*) as n
             from tickets where event_id = %s and checked_in_at is not null group by 1 order by 1""",
        (event_id,),
    )
    if slots:
        found = {r["slot"]: r["n"] for r in slots}
        start, end = slots[0]["slot"], slots[-1]["slot"]
        start = max(start, end - timedelta(minutes=30 * 23))
        data["arrivals"] = [{"slot": start + timedelta(minutes=30 * i), "n": found.get(start + timedelta(minutes=30 * i), 0)}
                            for i in range(int((end - start) / timedelta(minutes=30)) + 1)]
    data["daily_chart"] = column_chart(
        data["daily"], "registered", lambda r: r["day"].strftime("%d"),
        lambda r: f"{r['day']:%a %d %b}: {r['registered']} registered, {r['sent']} links sent",
    )
    data["arrivals_chart"] = column_chart(
        data["arrivals"], "n", lambda r: eat(r["slot"], "%H:%M"),
        lambda r: f"{eat(r['slot'], '%H:%M')}–{eat(r['slot'] + timedelta(minutes=30), '%H:%M')}: {r['n']} checked in",
    )
    if is_admin:
        data["staff"] = all_rows(
            """select checked_in_by as name, count(*) as n from tickets
                where event_id = %s and status = 'checked_in' group by 1 order by 2 desc limit 8""",
            (event_id,),
        )
        data["avg_hours"] = one(
            """select extract(epoch from avg(registered_at - link_sent_at)) / 3600 as hours from tickets
                where event_id = %s and registered_at is not null and link_sent_at is not null""",
            (event_id,),
        )["hours"]
    return data


def column_chart(rows, value, label, tip):
    """Turn rows into bars for the dashboard's column charts: height as % of the tallest bar."""
    top = max([r[value] for r in rows] + [1])
    return {"top": top, "bars": [{"value": r[value], "pct": round(100 * r[value] / top), "label": label(r), "tip": tip(r)}
                                 for r in rows]}


@bp.route("/send")
@login_required()
def send_page():
    return render_template("send.html", event=active_event())


@bp.route("/guests")
@login_required()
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
@login_required()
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
    show_phone = (lambda p: p or "") if session["role"] == "admin" else mask_phone  # staff see the last 3 digits only
    return jsonify([
        {
            "id": r["id"], "name": r["name"], "phone": show_phone(r["phone"]), "email": r["email"],
            "ticket": (STATUSES[r["status"]] + (f" (link sent {eat(r['link_sent_at'], '%d %b')})" if r["link_sent_at"] else ""))
                      if r["status"] else "",
        }
        for r in rows
    ])


@bp.route("/tickets/send", methods=["POST"])
@login_required()
def send_links():
    """Send links to one contact (the row's button) or every ticked contact (bulk button)."""
    event = active_event()
    if not event:
        flash("There is no active event. Create one on the Events page first.", "error")
        return redirect(url_for("admin.send_page"))
    ids = [request.form["only"]] if request.form.get("only") else request.form.getlist("contact_id")
    contacts = all_rows("select name, email from contacts where id = any(%s)",
                        ([int(i) for i in ids if i.isdigit()][:MAX_BULK],))
    if not contacts:
        flash("Nobody was selected.", "error")
    elif len(contacts) == 1:
        flash(*create_ticket_and_send(event, contacts[0]["name"] or contacts[0]["email"], contacts[0]["email"]))
    else:
        flash(*bulk_send(event, contacts))
    return redirect(url_for("admin.send_page"))


MAX_BULK = 500  # Brevo takes up to 1000 emails in one request; this keeps each send quick


def bulk_send(event, contacts):
    """Create tickets for many people and email all their links in ONE Brevo request.

    Returns one summary (message, category): one line per person would overflow the browser cookie.
    """
    created, skipped = [], []
    for c in contacts:
        ticket_id = uuid.uuid4()
        name = c["name"] or c["email"]
        if one("""insert into tickets (id, event_id, name, email, token_hash) values (%s, %s, %s, %s, %s)
                  on conflict (event_id, email) do nothing returning id""",
               (ticket_id, event["id"], name, c["email"], hash_token(make_token(ticket_id)))):
            created.append((ticket_id, name, c["email"]))
        else:
            skipped.append(name)
    note = f" {len(skipped)} already had a link and were skipped: {', '.join(skipped[:5])}{'…' if len(skipped) > 5 else ''}." if skipped else ""
    if not created:
        return "Everyone selected already has a link for this event." + note, "warning"
    try:
        send_template_batch("BREVO_LINK_TEMPLATE_ID",
                            [(email, name, link_params(ticket_id, name, event)) for ticket_id, name, email in created])
    except BrevoError as e:
        return (f"{len(created)} tickets were saved but the emails could not be sent: {e}. "
                "They show as \"Email not sent\" on the Guest list: press Resend there." + note, "error")
    run("update tickets set link_sent_at = now() where id = any(%s)", ([t[0] for t in created],))
    add_link_recipients_to_list(event, [email for _, _, email in created])
    return f"Links sent to {len(created)} guests." + note, "success" if not skipped else "warning"


@bp.route("/tickets/manual", methods=["POST"])
@login_required()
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


@bp.route("/tickets/group", methods=["POST"])
@login_required()
def add_group():
    """A group or company that paid: added by name and registered at once, no link to send."""
    event = active_event()
    name = " ".join(request.form.get("name", "").split())
    if not event:
        flash("There is no active event. Create one on the Events page first.", "error")
    elif not name:
        flash("Please type the group or company name.", "error")
    else:
        ticket_id = uuid.uuid4()
        # The "not exists" stops a double click (or a second staff member) adding the same group twice.
        added = one(
            """insert into tickets (id, event_id, name, token_hash, status, registered_at, is_group)
               select %s, %s, %s, %s, 'registered', now(), true
                where not exists (select 1 from tickets where event_id = %s and is_group and lower(name) = lower(%s))
               returning id""",
            (ticket_id, event["id"], name, hash_token(make_token(ticket_id)), event["id"], name),
        )
        flash(f"{name} is registered as a group and is on the guest list." if added
              else f"{name} is already on the guest list as a group.", "success" if added else "warning")
    return redirect(url_for("admin.send_page"))


@bp.route("/tickets/<uuid:ticket_id>/resend", methods=["POST"])
@login_required()
def resend(ticket_id):
    ticket = one("select * from tickets where id = %s", (ticket_id,)) or abort(404)
    if ticket["registered_at"]:
        text, category = f"{ticket['name']} has already registered, so the link is used up.", "warning"
    elif not ticket["email"]:
        text, category = f"{ticket['name']} has no email address, so no link can be sent.", "error"
    else:
        event = one("select * from events where id = %s", (ticket["event_id"],))
        text, category = email_link(ticket_id, ticket["name"], ticket["email"], event)
    if request.headers.get("X-CSRF"):  # the gate page asks in the background and shows the real result
        return jsonify(ok=category == "success", message=text)
    flash(text, category)
    return redirect(safe_next(request.form.get("back", ""), "admin.guests"))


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


def link_params(ticket_id, name, event):
    """What the Brevo link template can show: {{ params.NAME }}, LINK, EVENT, DATE and VENUE."""
    return {
        "NAME": name,
        "LINK": registration_link(ticket_id),
        "EVENT": event["name"],
        "DATE": event["date"].strftime("%A %d %B %Y"),
        "VENUE": event["venue"],
    }


def email_link(ticket_id, name, email, event):
    """Email the (same) personal link through the Brevo template. Returns (message, category)."""
    try:
        send_template("BREVO_LINK_TEMPLATE_ID", email, name, link_params(ticket_id, name, event), timeout=8)
    except BrevoError as e:
        return (f"The email to {name} ({email}) could not be sent: {e}. "
                "The ticket is saved; press Resend on the Guest list page to try again.", "error")
    run("update tickets set link_sent_at = now() where id = %s", (ticket_id,))
    add_link_recipients_to_list(event, [email])
    return f"Link sent to {name} ({email}).", "success"


def add_link_recipients_to_list(event, emails):
    """Put everyone who was sent a link on the event's Brevo list, registered or not.

    Never raises: the link email already went out, a list update failing must not hide that.
    """
    if not event.get("brevo_list_id"):
        return
    rows = all_rows("""select t.email, t.name, c.phone from tickets t left join contacts c on c.email = t.email
                        where t.event_id = %s and t.email = any(%s)""", (event["id"], emails))
    try:
        add_to_list([(r["email"], r["name"], r["phone"]) for r in rows], event["brevo_list_id"], timeout=5)
    except BrevoError as e:
        current_app.logger.warning("Could not add link recipients to Brevo list: %s", e)


@bp.route("/sync/retry", methods=["POST"])
@login_required("admin")
def retry_syncs():
    ok, tried = retry_failed_syncs()
    flash(f"Brevo sync: {ok} of {tried} succeeded.", "success" if ok == tried else "warning")
    return redirect(url_for("admin.home"))


# "Members" in the app are stored in the contacts table.
MEMBERS_PER_PAGE = 50


@bp.route("/members")
@login_required()
def members():
    """Searchable list of members. Staff can look but not import, and see only the end of phone numbers."""
    q = request.args.get("q", "").strip()
    page = max(request.args.get("page", 1, type=int), 1)
    like = like_pattern(q)
    # Only admins can search by phone: otherwise staff could uncover a masked number digit by digit.
    if session["role"] == "admin":
        where = "(%s = '' or c.name ilike %s or c.email ilike %s or c.profession ilike %s or c.phone ilike %s)"
        params = (q, like, like, like, like)
    else:
        where = "(%s = '' or c.name ilike %s or c.email ilike %s or c.profession ilike %s)"
        params = (q, like, like, like)
    rows = all_rows(
        f"""select c.*,
                   (select count(*) from tickets t where t.email = c.email and t.registered_at is not null) as events
              from contacts c where {where}
             order by lower(c.name), c.email
             limit %s offset %s""",
        params + (MEMBERS_PER_PAGE, (page - 1) * MEMBERS_PER_PAGE),
    )
    stats = one(
        f"""select count(*) as found,
                   (select count(*) from contacts) as total,
                   (select count(*) from contacts where profession is not null) as with_profession,
                   (select max(updated_at) from contacts) as last
              from contacts c where {where}""",
        params,
    )
    return render_template("members.html", members=rows, stats=stats, q=q, page=page,
                           pages=max((stats["found"] + MEMBERS_PER_PAGE - 1) // MEMBERS_PER_PAGE, 1),
                           is_admin=session["role"] == "admin")


@bp.route("/members/<int:member_id>", methods=["GET", "POST"])
@login_required()
def member(member_id):
    m = one("select * from contacts where id = %s", (member_id,)) or abort(404)
    if request.method == "POST":
        if session["role"] != "admin":
            abort(403)
        if request.form.get("action") == "delete":
            run("delete from contacts where id = %s", (member_id,))
            flash(f"{m['name'] or m['email']} was removed from Members. Their tickets and registrations are kept.", "success")
            return redirect(url_for("admin.members"))
        problem = save_member(member_id)
        if problem:
            flash(problem, "error")
        else:
            flash("Member details saved.", "success")
        return redirect(url_for("admin.member", member_id=member_id))
    # Every ticket for this person: sent to their email, or registered with their email.
    history = all_rows(
        """select e.name as event_name, e.date, e.is_test, t.status, t.link_sent_at, t.registered_at, t.checked_in_at,
                  a.phone as registered_phone
             from tickets t join events e on e.id = t.event_id left join attendees a on a.id = t.attendee_id
            where t.email = %s or a.email = %s
            order by e.date desc""",
        (m["email"], m["email"]),
    )
    return render_template("member.html", m=m, history=history, statuses=STATUSES, is_admin=session["role"] == "admin")


def member_form():
    """Read the add/edit member form. Returns ((name, email, phone, profession), None) or (None, problem)."""
    name = " ".join(request.form.get("name", "").split())
    email = clean_email(request.form.get("email"))
    typed_phone = request.form.get("phone", "").strip()
    phone = clean_phone(typed_phone) if typed_phone else None
    if not email:
        return None, "Please enter a valid email address."
    if typed_phone and not phone:
        return None, ("This phone number is not valid. Kenyan numbers like 0712 345 678 are fine; "
                      "for other countries start with + and the country code. Leave it empty if unknown.")
    return (name, email, phone, request.form.get("profession", "").strip()[:120] or None), None


def save_member(member_id):
    """Save the edit form for one member. Returns a problem message, or None when saved."""
    values, problem = member_form()
    if problem:
        return problem
    try:
        run("""update contacts set name = %s, email = %s, phone = %s, profession = %s, updated_at = now()
                where id = %s""", values + (member_id,))
    except psycopg.errors.UniqueViolation:
        return "Another member already uses this email address."
    return None


@bp.route("/members/add", methods=["POST"])
@login_required("admin")
def add_member():
    """Add one member by hand, for when there is no file to import."""
    values, problem = member_form()
    if problem:
        flash(problem, "error")
        return redirect(url_for("admin.members"))
    added = one("""insert into contacts (name, email, phone, profession) values (%s, %s, %s, %s)
                   on conflict (email) do nothing returning id""", values)
    if not added:
        flash(f"A member with the email {values[1]} already exists.", "error")
        return redirect(url_for("admin.members", q=values[1]))
    flash(f"{values[0] or values[1]} was added to Members.", "success")
    return redirect(url_for("admin.member", member_id=added["id"]))


@bp.route("/members/import", methods=["POST"])
@login_required("admin")
def import_members():
    upload = request.files.get("file")
    if not upload or not upload.filename:
        flash("Please choose the file first.", "error")
        return redirect(url_for("admin.members"))
    try:
        found, skipped = parse_members_file(upload.read(), upload.filename)
    except ValueError as e:
        flash(str(e), "error")
        return redirect(url_for("admin.members"))
    emails = list(found)
    # One statement for the whole file, matched on email: new members are added; for existing members the
    # profession is updated and name/phone are only filled in where they were empty. Nobody is duplicated.
    rows = all_rows(
        """insert into contacts (email, name, phone, profession)
           select * from unnest(%s::text[], %s::text[], %s::text[], %s::text[])
           on conflict (email) do update
              set name = case when contacts.name = '' then excluded.name else contacts.name end,
                  phone = coalesce(contacts.phone, excluded.phone),
                  profession = coalesce(excluded.profession, contacts.profession),
                  updated_at = now()
           returning (xmax = 0) as added""",
        (emails, [found[e]["name"] for e in emails], [found[e]["phone"] for e in emails],
         [found[e]["profession"] for e in emails]),
    ) if emails else []
    added = sum(r["added"] for r in rows)
    flash(f"Import finished: {added} new members, {len(rows) - added} existing members updated, "
          f"{skipped} rows skipped (no valid email).", "success")
    return redirect(url_for("admin.members"))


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
    # The leading \ufeff (byte order mark) lets Excel read names with accents correctly.
    return Response("\ufeff" + out.getvalue(), mimetype="text/csv",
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


@bp.route("/poster")
@login_required("admin")
def poster_stats():
    """Pick an event, give it a branded poster and share link, and see who used it."""
    events = all_rows("""select e.id, e.name, e.date, e.venue, e.active, p.code is not null as has_poster
                           from events e left join event_posters p on p.event_id = e.id order by e.date desc""")
    if not events:
        return render_template("poster_stats.html", events=[], event=None)
    wanted = request.args.get("event")
    event = (next((e for e in events if str(e["id"]) == wanted), None)
             or next((e for e in events if e["active"]), None) or events[0])
    poster = one("""select code, spot_x, spot_y, spot_r, layout, caption, extract(epoch from updated_at)::bigint as version
                      from event_posters where event_id = %s""", (event["id"],))
    stats = one("""select count(*) as people, coalesce(sum(opens), 0) as opens,
                          (select count(*) from poster_makes where event_id = %(id)s) as made
                     from poster_visits where event_id = %(id)s""", {"id": event["id"]})
    rows = all_rows("select name, made_at from poster_makes where event_id = %s order by made_at desc limit 2000",
                    (event["id"],))
    link = f"{os.environ['BASE_URL'].rstrip('/')}/poster/{poster['code']}" if poster else None
    return render_template("poster_stats.html", events=events, event=event, poster=poster, stats=stats, rows=rows,
                           link=link, date=long_date(event["date"]),
                           caption=poster["caption"] if poster and poster["caption"] else poster_caption(event))


@bp.route("/poster/<int:event_id>", methods=["POST"])
@login_required("admin")
def save_poster(event_id):
    one("select id from events where id = %s", (event_id,)) or abort(404)
    back = redirect(url_for("admin.poster_stats", event=event_id))
    try:
        x, y, r = (float(request.form[k]) for k in ("x", "y", "r"))
    except (KeyError, ValueError):
        x = y = r = -1.0
    layout = poster_layout(request.form.get("layout"))
    if not (0 <= x <= 1 and 0 <= y <= 1 and 0.02 <= r <= 0.3) or layout is False:
        flash("The positions were not saved. Please refresh the page and try again.", "error")
        return back
    upload = request.files.get("image")
    image = upload.read() if upload and upload.filename else None
    mime = image_type(image) if image else None
    if image and not mime:  # judged by the file's bytes, so a renamed or harmful file is refused
        flash("Please upload the poster as a JPG or PNG picture.", "error")
        return back
    caption = request.form.get("caption", "").strip()[:1000]
    if image:
        run("""insert into event_posters (event_id, code, image, mime, spot_x, spot_y, spot_r, layout, caption)
               values (%s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s)
               on conflict (event_id) do update set image = excluded.image, mime = excluded.mime,
                   spot_x = excluded.spot_x, spot_y = excluded.spot_y, spot_r = excluded.spot_r,
                   layout = excluded.layout, caption = excluded.caption, updated_at = now()""",
            (event_id, secrets.token_urlsafe(6), image, mime, x, y, r, layout, caption))
    elif not run("""update event_posters set spot_x = %s, spot_y = %s, spot_r = %s, layout = %s::jsonb, caption = %s,
                           updated_at = now()
                     where event_id = %s""", (x, y, r, layout, caption, event_id)):
        flash("Please choose the poster picture first.", "error")
        return back
    flash("Poster saved. Share the link below – guests can make their poster straight away.", "success")
    return back


def poster_layout(raw):
    """The ribbon and name positions sent by the editor, checked number by number.
    Returns JSON text to store, None for "under the photo", or False if anything is out of range."""
    if not raw or raw == "null":
        return None
    try:
        data = json.loads(raw)
        layout = {part: {k: round(float(data[part][k]), 4) for k in ("x", "y", "size")} for part in ("badge", "name")}
    except (ValueError, TypeError, KeyError):
        return False
    if all(0 <= p["x"] <= 1 and 0 <= p["y"] <= 1 and 0.005 <= p["size"] <= 0.12 for p in layout.values()):
        return json.dumps(layout)
    return False


@bp.route("/qa", methods=["GET", "POST"])
@login_required("admin")
def qa_pads():
    """Create live Q&A pads for an event, each open only between the times the admin sets."""
    if request.method == "POST":
        action, pad_id = request.form.get("action"), request.form.get("pad_id")
        if action == "delete":
            run("delete from qa_pads where id = %s", (pad_id,))
            flash("Q&A pad deleted.", "success")
            return redirect(url_for("admin.qa_pads"))
        title = " ".join(request.form.get("title", "").split())[:100]
        try:
            opens, closes = (datetime.fromisoformat(request.form[k]).replace(tzinfo=EAT) for k in ("opens_at", "closes_at"))
        except (KeyError, ValueError):
            opens = closes = None
        event = one("select id, name from events where id = %s", (request.form.get("event_id"),))
        if not event or not opens or not closes or closes <= opens:
            flash("Please choose the event and set a closing time after the opening time.", "error")
            return redirect(url_for("admin.qa_pads", edit=pad_id))
        values = (event["id"], title or f"Questions – {event['name']}", opens, closes)
        if action == "update":
            # A pad that has closed is a record of what was asked: it can be viewed or deleted, not changed.
            if run("""update qa_pads set event_id = %s, title = %s, opens_at = %s, closes_at = %s
                       where id = %s and closes_at > now()""", values + (pad_id,)):
                flash("Q&A pad saved.", "success")
            else:
                flash("This Q&A has closed, so it can no longer be edited. You can still open it to see the questions.", "error")
            return redirect(url_for("admin.qa_pads"))
        pad = one("""insert into qa_pads (event_id, title, opens_at, closes_at, code)
                     values (%s, %s, %s, %s, %s) returning id""", values + (secrets.token_urlsafe(9),))
        return redirect(url_for("admin.qa_screen", pad_id=pad["id"]))  # the form opens this in a new tab

    events = all_rows("select id, name, date, venue, active from events order by date desc")
    pads = all_rows(
        """select q.*, e.name as event_name,
                  case when now() < q.opens_at then 'scheduled' when now() > q.closes_at then 'closed' else 'open' end as state,
                  (select count(*) from qa_entries x where x.pad_id = q.id and x.status = 'sent') as questions
             from qa_pads q join events e on e.id = q.event_id order by q.opens_at desc"""
    )
    editing = next((q for q in pads if str(q["id"]) == request.args.get("edit") and q["state"] != "closed"), None)
    # New pads: open now until the end of the active (or newest) event's day.
    event = next((e for e in events if e["active"]), events[0] if events else None)
    now = datetime.now(EAT).replace(second=0, microsecond=0)
    closes = datetime.combine(event["date"], datetime.min.time(), EAT).replace(hour=23) if event else now
    defaults = {"opens_at": now, "closes_at": closes if closes > now else now + timedelta(hours=3)}
    return render_template("qa_pads.html", events=events, pads=pads, editing=editing, defaults=defaults,
                           base=os.environ["BASE_URL"].rstrip("/"))


@bp.route("/qa/<int:pad_id>/screen")
@login_required("admin")
def qa_screen(pad_id):
    """The big-screen view: QR code to join, and the questions appearing live."""
    pad = one("""select q.*, e.name as event_name, now() between q.opens_at and q.closes_at as is_open,
                        now() > q.closes_at as is_closed
                   from qa_pads q join events e on e.id = q.event_id where q.id = %s""", (pad_id,)) or abort(404)
    link = f"{os.environ['BASE_URL'].rstrip('/')}/qa/{pad['code']}"
    qr = segno.make(link, error="h", boost_error=False)  # "h": still scans with the emblem covering the middle
    return render_template("qa_screen.html", pad=pad, link=link, control=request.args.get("control") == "1", qr_svg=qr.svg_data_uri(scale=10, dark="#0f2a1b"),
                           qr_png=qr.png_data_uri(scale=24, border=2, dark="#0f2a1b"))


@bp.route("/qa/<int:pad_id>/remove/<int:entry_id>", methods=["POST"])
@login_required("admin")
def qa_remove(pad_id, entry_id):
    run("""update qa_entries set status = 'removed', version = nextval('qa_version')
            where id = %s and pad_id = %s""", (entry_id, pad_id))
    return jsonify(ok=True)


@bp.route("/qa/<int:pad_id>/display", methods=["POST"])
@login_required("admin")
def qa_display(pad_id):
    """What the big screen and phones show: every question ('all'), only the QR code ('qr'), or one chosen question."""
    mode = request.form.get("mode")
    if mode not in ("all", "qr", "one"):
        return jsonify(error="Unknown screen mode."), 400
    run("update qa_pads set display = %s, shown_entry = %s where id = %s",
        (mode, request.form.get("entry", type=int) if mode == "one" else None, pad_id))
    return jsonify(ok=True)


@bp.route("/users", methods=["GET", "POST"])
@login_required("admin")
def users():
    """Create staff/admin accounts, switch them on or off, and reset passwords.

    New and reset accounts get a one-time code; the person must choose their own password when they log in with it.
    """
    if request.method == "POST":
        action = request.form.get("action")
        user_id = request.form.get("user_id", "")
        code = one_time_code()
        if action == "create":
            name = " ".join(request.form.get("name", "").split())
            email = clean_email(request.form.get("email"))
            role = request.form.get("role")
            if not name or not email or role not in ("admin", "staff"):
                flash("Please give a name, a valid email and a role.", "error")
            elif one("""insert into users (name, email, password_hash, role, must_change_password)
                        values (%s, %s, %s, %s, true) on conflict (email) do nothing returning id""",
                     (name, email, generate_password_hash(code), role)):
                flash(f"Account created for {name}. Their one-time code is {code}. Give it to them in person: "
                      "they log in with their email and this code, then choose their own password.", "code")
            else:
                flash("An account with this email already exists. Use 'Reset password' on it instead.", "error")
        elif action == "toggle":
            if user_id == str(session["user_id"]):
                flash("You cannot switch off your own account.", "error")
            else:
                run("update users set active = not active where id = %s", (user_id,))
                flash("Account updated.", "success")
        elif action == "reset":
            user = one("""update users set password_hash = %s, must_change_password = true where id = %s
                          returning name""", (generate_password_hash(code), user_id))
            if user:
                flash(f"Password reset for {user['name']}. Their one-time code is {code}. They log in with it "
                      "and then choose a new password. Their old password no longer works.", "code")
        return redirect(url_for("admin.users"))
    rows = all_rows(
        "select id, name, email, role, active, must_change_password, created_at from users order by role, name"
    )
    return render_template("users.html", users=rows)


@bp.route("/events", methods=["GET", "POST"])
@login_required("admin")
def events():
    if request.method == "POST":
        action = request.form.get("action")
        if action in ("create", "update"):
            name = " ".join(request.form.get("name", "").split())
            try:
                event_date = date.fromisoformat(request.form.get("date", ""))
            except ValueError:
                event_date = None
            list_id = request.form.get("brevo_list_id", "").strip()
            values = (name, event_date, request.form.get("venue", "").strip(),
                      bool(request.form.get("is_test")), int(list_id) if list_id.isdigit() else None)
            if not name or not event_date or (list_id and not list_id.isdigit()):
                flash("Please give the event a name and a date. The Brevo list ID must be a number (or empty).", "error")
                return redirect(url_for("admin.events", edit=request.form.get("event_id") or None))
            if action == "create":
                run("insert into events (name, date, venue, is_test, brevo_list_id) values (%s, %s, %s, %s, %s)", values)
                flash(f"Event '{name}' created. Press 'Make active' to open it.", "success")
            else:
                run("update events set name = %s, date = %s, venue = %s, is_test = %s, brevo_list_id = %s where id = %s",
                    values + (request.form.get("event_id"),))
                flash(f"Event '{name}' saved. Emails sent from now on use the new details.", "success")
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
    editing = next((e for e in rows if str(e["id"]) == request.args.get("edit")), None)
    return render_template("events.html", events=rows, editing=editing)
