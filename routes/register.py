"""The public guest pages: registration (/register/<token>) and the poster maker (/poster)."""
import io
import os

import psycopg
from PIL import Image
from flask import Blueprint, Response, abort, redirect, render_template, request, url_for

from auth import client_ip
from brevo import sync_attendee
from db import add_failure, get_db, is_blocked, one, run
from helpers import clean_phone, clean_poster_name, hash_token, long_date, message, poster_caption

bp = Blueprint("register", __name__)

CONTACT_YPF = "Please contact YPF for help."


class LinkAlreadyUsed(Exception):
    pass


@bp.route("/register/<token>", methods=["GET", "POST"])
def register(token):
    key = "register:" + client_ip()
    if is_blocked(key):
        return message("Too many attempts", "Please wait 10 minutes and try again.", 429)

    ticket = one(
        """select t.*, e.name as event_name, e.date as event_date, e.venue, e.active as event_active, e.is_test
             from tickets t join events e on e.id = t.event_id
            where t.token_hash = %s""",
        (hash_token(token),),
    )
    if not ticket:
        add_failure(key)  # wrong links count towards the guessing limit
        return message("This link does not work",
                       "Please make sure you opened the full link from your email. " + CONTACT_YPF, 404)
    if ticket["registered_at"]:
        return message("Already registered",
                       "This link has already been used to register, so it cannot be used again. "
                       "If you did not register, " + CONTACT_YPF.lower(), ok=False)
    if not ticket["event_active"]:
        return message("Registration closed",
                       "This link is for an event that is not open for registration. " + CONTACT_YPF, ok=False)

    form = {"name": ticket["name"], "phone": "", "consent": False}
    errors = {}
    if request.method == "POST":
        form, phone, errors = check_guest_form()
        if not errors:
            problem, attendee_id = save_registration(ticket, form["name"], phone)
            if problem is None:
                sync_attendee(attendee_id)  # never fails the registration; failures are retried later
                return message("You are registered!",
                               f"Thank you, {form['name']}. You are registered for {ticket['event_name']}. "
                               "On the day, staff will find you by name at the gate.")
            errors["form"] = problem

    return render_template("register.html", ticket=ticket, form=form, errors=errors), (400 if errors else 200)


@bp.route("/poster")
def latest_poster():
    """The first poster link ever shared: now opens the active event's poster (or the newest one)."""
    row = one("""select p.code from event_posters p join events e on e.id = p.event_id
                  order by e.active desc, p.updated_at desc limit 1""") or abort(404)
    return redirect(url_for("register.poster", code=row["code"]))


@bp.route("/poster/<code>")
def poster(code):
    """Public page where anyone makes their own "I'll be attending" poster. All drawing happens in the browser."""
    p = one("""select p.event_id, p.code, p.spot_x, p.spot_y, p.spot_r, p.layout, p.caption,
                      extract(epoch from p.updated_at)::bigint as version, e.name, e.date, e.venue
                 from event_posters p join events e on e.id = p.event_id where p.code = %s""", (code,)) or abort(404)
    run("""insert into poster_visits (visitor, event_id) values (%s, %s)
           on conflict (visitor) do update set opens = poster_visits.opens + 1, last_at = now()""",
        (poster_visitor(p["event_id"]), p["event_id"]))
    caption = p["caption"] or poster_caption(p)
    base = os.environ["BASE_URL"].rstrip("/")  # link previews need full addresses
    return render_template("poster.html", p=p, date=long_date(p["date"]),
                           caption=caption,  # no poster link: only registered guests should make one
                           page_url=f"{base}/poster/{code}",
                           image_url=f"{base}/poster/{code}/preview?v={p['version']}")


@bp.route("/poster/<code>/image")
def poster_image(code):
    row = one("select image, mime from event_posters where code = %s", (code,)) or abort(404)
    # The address carries ?v=<last change>, so browsers and Vercel's CDN may keep it for good.
    return Response(bytes(row["image"]), mimetype=row["mime"],
                    headers={"Cache-Control": "public, max-age=31536000, s-maxage=31536000, immutable"})


@bp.route("/poster/<code>/preview")
def poster_preview(code):
    """A small JPG of the poster for link previews: WhatsApp skips thumbnails much over 300 KB."""
    row = one("select image from event_posters where code = %s", (code,)) or abort(404)
    img = Image.open(io.BytesIO(bytes(row["image"]))).convert("RGB")
    img.thumbnail((800, 800))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=75, optimize=True)
    return Response(out.getvalue(), mimetype="image/jpeg",
                    headers={"Cache-Control": "public, max-age=31536000, s-maxage=31536000, immutable"})


@bp.route("/poster/<code>/made", methods=["POST"])
def poster_made(code):
    """Sent by the page when someone downloads or shares a poster, so admins can see who made one."""
    key = "poster:" + client_ip()
    name = clean_poster_name(request.form.get("name"))
    if is_blocked(key, limit=30) or not name:
        return "", 204  # nothing useful to tell the page either way
    add_failure(key)  # counts posts per network, not real failures
    p = one("select event_id from event_posters where code = %s", (code,)) or abort(404)
    run("insert into poster_makes (visitor, event_id, name) values (%s, %s, %s) on conflict do nothing",
        (poster_visitor(p["event_id"]), p["event_id"], name))
    return "", 204


def poster_visitor(event_id):
    """Tells visitors apart without storing their network address: a salted hash of event + address + browser."""
    return hash_token(f"{os.environ['TOKEN_SECRET']}{event_id}{client_ip()}{request.headers.get('User-Agent', '')}")


def check_guest_form():
    """Read and check name, phone and consent from the posted form. Returns (form, clean_phone, errors)."""
    form = {
        "name": " ".join(request.form.get("name", "").split()),  # trim and collapse spaces
        "phone": request.form.get("phone", "").strip(),
        "consent": bool(request.form.get("consent")),
    }
    phone = clean_phone(form["phone"])
    errors = {}
    if not 2 <= len(form["name"]) <= 100:
        errors["name"] = "Please enter the full name."
    if not phone:
        errors["phone"] = ("This phone number is not valid. Kenyan numbers like 0712 345 678 are fine; "
                           "for other countries start with + and the country code.")
    if not form["consent"]:
        errors["consent"] = "Please tick the box to agree before registering."
    return form, phone, errors


def save_registration(ticket, name, phone):
    """Save the guest and use up the link, all-or-nothing. Returns (problem_message or None, attendee_id)."""
    email = ticket["email"]
    try:
        with get_db().transaction():
            by_email = one("select id from attendees where email = %s", (email,)) if email else None
            by_phone = one("select id, email, name from attendees where phone = %s", (phone,))
            # Phone and email each identify one person, so a phone already owned by another email is refused.
            if by_phone and by_phone["email"] and email and by_phone["email"] != email:
                return ("This phone number is already registered with a different email address. " + CONTACT_YPF), None
            # A person registered at the gate without email can't be taken over by someone typing their phone number.
            if by_phone and not by_phone["email"] and email:
                return ("This phone number is already registered to someone else. " + CONTACT_YPF), None
            # Nor can a guest without email take over the record of whoever owns the phone (e.g. a mistyped number).
            if by_phone and not email and by_phone["name"].lower() != name.lower():
                return ("This phone number is already registered to someone else. " + CONTACT_YPF), None

            existing = by_email or by_phone
            if existing:
                attendee_id = existing["id"]
                run(
                    """update attendees
                          set name = %s, phone = %s, email = coalesce(%s, email), consent_given_at = now(),
                              brevo_synced_at = null, updated_at = now()
                        where id = %s""",
                    (name, phone, email, attendee_id),
                )
            else:
                attendee_id = one(
                    "insert into attendees (name, phone, email, consent_given_at) values (%s, %s, %s, now()) returning id",
                    (name, phone, email),
                )["id"]

            # The "registered_at is null" condition makes the link single-use even if two submissions race.
            if not run(
                """update tickets set status = case status when 'checked_in' then status else 'registered' end,
                          registered_at = now(), attendee_id = %s
                    where id = %s and registered_at is null""",
                (attendee_id, ticket["id"]),
            ):
                raise LinkAlreadyUsed
    except LinkAlreadyUsed:
        return "This link has already been used to register. " + CONTACT_YPF, None
    except psycopg.errors.UniqueViolation:
        return ("These details are already registered (perhaps on another ticket for this event). " + CONTACT_YPF), None
    return None, attendee_id
