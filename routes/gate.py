"""Gate check-in: search, check in, undo, live counts, and registering guests on the spot."""
import uuid

import psycopg
from flask import Blueprint, current_app, flash, jsonify, redirect, render_template, request, session, url_for

from auth import login_required
from brevo import BrevoError, send_template, sync_attendee
from db import all_rows, get_db, one, run
from helpers import clean_email, eat, hash_token, like_pattern, make_token, message
from routes.admin import active_event
from routes.register import check_guest_form, save_registration

bp = Blueprint("gate", __name__, url_prefix="/gate")

ACTIVE = "(select id from events where active)"


def counts(event_id):
    return one(
        """select count(*) filter (where status = 'checked_in') as checked_in,
                  count(*) filter (where status in ('registered', 'checked_in')) as registered,
                  count(*) filter (where status = 'link_sent') as not_registered
             from tickets where event_id = %s""",
        (event_id,),
    )


def short_time(when):
    return eat(when, "%I:%M %p").lstrip("0").lower()  # e.g. 6:42 pm


@bp.route("/")
@login_required()
def home():
    event = active_event()
    if not event:
        return message("No active event", "An admin needs to make an event active first.", ok=False)
    return render_template("gate.html", event=event, counts=counts(event["id"]))


@bp.route("/counts")
@login_required()
def live_counts():
    event = active_event()
    return jsonify(counts(event["id"]) if event else {})


@bp.route("/search")
@login_required()
def search():
    """Type-ahead search by name for the active event. Shows the last 3 phone digits to tell people apart."""
    q = request.args.get("q", "").strip()
    if len(q) < 2:
        return jsonify([])
    like = like_pattern(q)
    rows = all_rows(
        f"""select t.id, coalesce(a.name, t.name) as name, a.phone, t.status, t.email, t.checked_in_at, t.checked_in_by
              from tickets t left join attendees a on a.id = t.attendee_id
             where t.event_id = {ACTIVE} and (t.name ilike %s or a.name ilike %s)
             order by 2 limit 20""",
        (like, like),
    )
    return jsonify([
        {
            "id": str(r["id"]), "name": r["name"], "status": r["status"], "has_email": bool(r["email"]),
            "phone_end": r["phone"][-3:] if r["phone"] else "",
            "checked_in": f"by {r['checked_in_by']} at {short_time(r['checked_in_at'])}" if r["checked_in_at"] else "",
        }
        for r in rows
    ])


@bp.route("/checkin/<uuid:ticket_id>", methods=["POST"])
@login_required()
def check_in(ticket_id):
    return do_check_in(ticket_id, "registered")


@bp.route("/honour/<uuid:ticket_id>", methods=["POST"])
@login_required()
def check_in_by_name(ticket_id):
    """Guests of honour (e.g. seniors) who paid but never registered: check them in by name, no form."""
    return do_check_in(ticket_id, "link_sent")


@bp.route("/walk-in", methods=["POST"])
@login_required()
def walk_in():
    """A guest who is on no list (a senior without a ticket, a visitor): record them as attended by name only."""
    event = active_event()
    name = " ".join(request.form.get("name", "").split())
    raw_email = request.form.get("email", "").strip()
    email = clean_email(raw_email) if raw_email else None  # optional: only for the welcome email
    if not event or not 2 <= len(name) <= 100:
        return jsonify(ok=False, message="Type the guest's full name first."), 400
    if raw_email and not email:
        return jsonify(ok=False, message=f"“{raw_email}” is not a valid email. Try again, or leave it empty."), 400
    staff, new_id = session["name"], uuid.uuid4()
    with get_db().transaction():
        added = one(
            """insert into tickets (id, event_id, name, email, token_hash, status, checked_in_at, checked_in_by)
               values (%s, %s, %s, %s, %s, 'checked_in', now(), %s)
               on conflict (event_id, email) do nothing returning id""",
            (new_id, event["id"], name, email, hash_token(make_token(new_id)), staff),
        )
        if added:
            run("insert into checkin_log (ticket_id, action, staff_user) values (%s, 'check_in', %s)", (new_id, staff))
    if not added:
        return jsonify(ok=False, message="This email already has a ticket for this event. Search for the guest instead."), 409
    return jsonify(ok=True, message=f"{name} is checked in.", welcome=f"/gate/welcome/{new_id}" if email else None)


def do_check_in(ticket_id, from_status):
    staff = session["name"]
    with get_db().transaction():
        # The status condition means only the first of two simultaneous clicks can succeed.
        done = one(
            f"""update tickets set status = 'checked_in', checked_in_at = now(), checked_in_by = %s
                 where id = %s and status = %s and event_id = {ACTIVE}
                returning name""",
            (staff, ticket_id, from_status),
        )
        if done:
            run("insert into checkin_log (ticket_id, action, staff_user) values (%s, 'check_in', %s)", (ticket_id, staff))
    if not done:
        return jsonify(ok=False, message=why_not_checked_in(ticket_id)), 409
    # Answer at once; the page then asks for the welcome email separately, so staff never wait for Brevo.
    return jsonify(ok=True, message=f"{done['name']} is checked in.", welcome=f"/gate/welcome/{ticket_id}")


@bp.route("/welcome/<uuid:ticket_id>", methods=["POST"])
@login_required()
def welcome(ticket_id):
    return jsonify(note=send_welcome(ticket_id).strip(" ()"))


def why_not_checked_in(ticket_id):
    t = one("select status, checked_in_by, checked_in_at from tickets where id = %s", (ticket_id,))
    if not t:
        return "Guest not found."
    if t["status"] == "checked_in":
        return f"Already checked in by {t['checked_in_by']} at {short_time(t['checked_in_at'])}."
    if t["status"] == "link_sent":
        return "This guest has not registered yet. Ask an admin to register them."
    return "This guest belongs to an event that is not active."


def send_welcome(ticket_id):
    """Send the welcome email once per ticket. Never blocks the check-in. Returns a note for staff ('' if fine)."""
    t = one(
        """select coalesce(a.name, t.name) as name, coalesce(t.email, a.email) as email, e.name as event_name
             from tickets t join events e on e.id = t.event_id left join attendees a on a.id = t.attendee_id
            where t.id = %s and t.status = 'checked_in'""",
        (ticket_id,),
    )
    if not t:
        return ""  # only guests who are checked in get a welcome
    if not t["email"]:
        return " (No email address, so no welcome email.)"
    # Claim the welcome first: if it was already sent (e.g. check-in undone and repeated), stop here.
    if not run("update tickets set welcome_sent_at = now() where id = %s and welcome_sent_at is null", (ticket_id,)):
        return ""
    try:
        send_template("BREVO_WELCOME_TEMPLATE_ID", t["email"], t["name"],
                      {"NAME": t["name"], "EVENT": t["event_name"]}, timeout=8)
    except BrevoError as e:
        # Release the claim so a later undo + check-in can try again.
        run("update tickets set welcome_sent_at = null where id = %s", (ticket_id,))
        current_app.logger.warning("Welcome email failed for ticket %s: %s", ticket_id, e)
        return " (The welcome email could not be sent.)"
    return ""


@bp.route("/undo/<uuid:ticket_id>", methods=["POST"])
@login_required()
def undo(ticket_id):
    staff = session["name"]
    with get_db().transaction():
        done = one(
            f"""update tickets set checked_in_at = null, checked_in_by = null,
                       status = case when registered_at is null then 'link_sent' else 'registered' end
                 where id = %s and status = 'checked_in' and event_id = {ACTIVE}
                returning name""",
            (ticket_id,),
        )
        if done:
            run("insert into checkin_log (ticket_id, action, staff_user) values (%s, 'undo', %s)", (ticket_id, staff))
    if not done:
        return jsonify(ok=False, message="This guest is not checked in, so there is nothing to undo."), 409
    return jsonify(ok=True, message=f"Check-in undone for {done['name']}.")


@bp.route("/register", methods=["GET", "POST"])
@login_required("admin")
def register_on_spot():
    """Admin registers a guest at the gate: either a paid guest with an unused link (?ticket=<id>),
    or a new guest with no ticket (email optional)."""
    event = active_event()
    if not event:
        return message("No active event", "Make an event active first.", ok=False)
    ticket = None
    try:
        ticket_id = uuid.UUID(request.values.get("ticket", ""))
        ticket = one("select * from tickets where id = %s and event_id = %s", (ticket_id, event["id"]))
    except ValueError:
        pass
    if ticket and ticket["registered_at"]:
        flash(f"{ticket['name']} is already registered. Search for them and check them in.", "warning")
        return redirect(url_for("gate.home"))

    form = {"name": ticket["name"] if ticket else "", "phone": "", "email": "", "consent": False}
    errors = {}
    if request.method == "POST":
        form, phone, errors = check_guest_form()
        form["email"] = request.form.get("email", "").strip()
        email = clean_email(form["email"]) if not ticket else ticket["email"]
        if not ticket and form["email"] and not email:
            errors["email"] = "This email is not valid. Leave it empty if the guest has no email."
        if not errors:
            problem = register_guest(event, ticket, form["name"], phone, email)
            if not problem:
                flash(f"{form['name']} is registered. Now search for them and press Check in.", "success")
                return redirect(url_for("gate.home"))
            errors["form"] = problem
    return render_template("gate_register.html", event=event, ticket=ticket, form=form, errors=errors), (400 if errors else 200)


def register_guest(event, ticket, name, phone, email):
    """Create a ticket if needed and register the guest, all-or-nothing. Returns a problem message or None."""
    with get_db().transaction():
        if not ticket:
            new_id = uuid.uuid4()
            ticket = one(
                """insert into tickets (id, event_id, name, email, token_hash) values (%s, %s, %s, %s, %s)
                   on conflict (event_id, email) do nothing returning *""",
                (new_id, event["id"], name, email, hash_token(make_token(new_id))),
            )
            if not ticket:
                return "This email already has a ticket for this event. Search for the guest on the gate page instead."
        problem, attendee_id = save_registration(ticket, name, phone)
        if problem:
            raise psycopg.Rollback  # also removes the ticket created above; psycopg ends the block quietly
    if problem:
        return problem
    sync_attendee(attendee_id)  # never fails the registration
    return None
