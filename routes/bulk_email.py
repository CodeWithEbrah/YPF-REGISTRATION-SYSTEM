"""Bulk email (admins only): write an email in the YPF design and send it to a Brevo list and/or typed-in addresses,
without building a template and campaign by hand in Brevo.

Sending to a list creates a Brevo campaign and sends it at once, so Brevo leaves out people who unsubscribed and
the campaign shows in Brevo's reports. Typed-in addresses are sent as individual emails (nobody sees the others).
"""
import json
import logging
import re

import psycopg
from datetime import datetime, timedelta

from flask import Blueprint, abort, flash, make_response, redirect, render_template, request, session, url_for
from markupsafe import Markup, escape

from auth import login_required
from brevo import BrevoError, contact_lists, send_campaign, send_html, senders
from db import all_rows, one, run
from helpers import EAT, clean_email, long_date

bp = Blueprint("bulk_email", __name__, url_prefix="/admin/email")

FIELDS = ["sender_id", "look", "signoff", "subject", "preview_text", "eyebrow", "heading", "body", "button_text", "button_link",
          "list_id", "extra_emails", "when", "send_at"]
NAME_TAG = '{{ contact.FIRSTNAME | default : "friend" }}'  # Brevo fills in each contact's name
MAX_EXTRA = 1000
TYPED_SCHEDULE_LIMIT = timedelta(hours=72)  # Brevo schedules single emails at most 72 hours ahead

URL = re.compile(r"https?://[^\s<]+[^\s<.,;:!?)\]*]")
BOLD = re.compile(r"\*\*(.+?)\*\*")


def format_body(text, name):
    """Plain text to email HTML: a blank line starts a new paragraph, **bold**, web addresses become links,
    and {name} becomes the person's name."""
    paragraphs = []
    for part in re.split(r"\n\s*\n", text.strip()):
        html = str(escape(part.strip()))
        html = URL.sub(lambda m: f'<a href="{m.group(0)}" target="_blank" style="color:#2f7a1f;">{m.group(0)}</a>', html)
        html = BOLD.sub(r"<strong>\1</strong>", html)
        html = html.replace("\n", "<br>").replace("{name}", name)
        paragraphs.append(f'<p style="margin:0 0 16px 0;">{html}</p>')
    return Markup("".join(paragraphs))


def build_email(f, name=NAME_TAG, unsubscribe=False):
    return render_template(
        "email_ypf.html", subject=f["subject"], preview_text=f["preview_text"], eyebrow=f["eyebrow"],
        heading=f["heading"], body=format_body(f["body"], name), button_text=f["button_text"],
        button_link=f["button_link"], unsubscribe=unsubscribe, letter=f["look"] == "letter",
        signoff=f["signoff"] or "Warm regards,",
    )


def parse_emails(text):
    """Split typed addresses (commas, spaces, semicolons or new lines). Returns (good, bad), duplicates removed."""
    good, bad = [], []
    for item in re.split(r"[\s,;]+", text or ""):
        if not item:
            continue
        email = clean_email(item.strip("<>"))
        if email is None:
            bad.append(item)
        elif email not in good:
            good.append(email)
    return good, bad


def send_time(f, now=None):
    """When to send: None for now, or the chosen time in Kenya time. Returns (time, error)."""
    if f["when"] != "later":
        return None, None
    try:
        at = datetime.strptime(f["send_at"], "%Y-%m-%dT%H:%M").replace(tzinfo=EAT)
    except ValueError:
        return None, "Choose the date and time to send it."
    now = now or datetime.now(EAT)
    if at < now + timedelta(minutes=5):
        return None, "Choose a time at least 5 minutes from now, or pick Send now."
    if at > now + timedelta(days=365):
        return None, "Choose a time within the next year."
    if f["extra_emails"].strip() and at > now + TYPED_SCHEDULE_LIMIT:
        return None, ("Typed-in addresses can be scheduled at most 3 days ahead (Brevo's limit). "
                      "Choose an earlier time, or put those people on a Brevo list.")
    return at, None


def check(f, require_recipients):
    """Errors in the form, as a list of sentences."""
    errors = []
    if not f["subject"]:
        errors.append("Write a subject.")
    if not f["body"]:
        errors.append("Write the message.")
    if f["button_text"] and not re.fullmatch(r"https?://\S+", f["button_link"]):
        errors.append("The button needs a link starting with https://")
    _, bad = parse_emails(f["extra_emails"])
    if bad:
        errors.append("These addresses don't look right: " + ", ".join(bad[:10]))
    if require_recipients and not f["list_id"] and not f["extra_emails"].strip():
        errors.append("Choose a Brevo list or type at least one email address.")
    if len(f["subject"]) > 200 or len(f["body"]) > 20000:
        errors.append("The subject or the message is too long.")
    return errors


def premade_templates():
    """Starting points the admin can pick and then edit. {name} becomes each person's name."""
    event = one("select * from events where active")
    ev_name = event["name"] if event else "the YPF Annual Dinner"
    ev_when = long_date(event["date"]) if event else "[date]"
    ev_where = (event["venue"] or "[venue]") if event else "[venue]"
    return [
        {"key": "blank", "label": "Blank: write my own", "subject": "", "preview_text": "", "eyebrow": "", "heading": "",
         "body": "Dear {name},\n\n", "button_text": "", "button_link": "", "look": "ypf", "signoff": "Warm regards,"},
        {"key": "invite", "label": "Event invitation",
         "subject": f"You're invited: {ev_name}", "preview_text": f"Join us on {ev_when} at {ev_where}.",
         "eyebrow": "You're invited", "heading": ev_name,
         "body": f"Dear {{name}},\n\nWe are delighted to invite you to **{ev_name}** on **{ev_when}** at "
                 f"**{ev_where}**.\n\nIt will be an evening of inspiring conversations, meaningful connections and "
                 "great company with fellow young professionals.\n\nSeats are limited, so please confirm early.",
         "button_text": "Get your ticket", "button_link": "https://ypfkenya.org", "look": "ypf", "signoff": "Warm regards,"},
        {"key": "reminder", "label": "Event reminder",
         "subject": f"Reminder: {ev_name} is coming up", "preview_text": f"{ev_when} at {ev_where}. We can't wait to see you.",
         "eyebrow": "Friendly reminder", "heading": f"{ev_name} is almost here",
         "body": f"Dear {{name}},\n\nThis is a friendly reminder that **{ev_name}** takes place on **{ev_when}** "
                 f"at **{ev_where}**.\n\nPlease arrive early for check-in and have your registration QR code ready "
                 "on your phone.\n\nWe look forward to seeing you there.",
         "button_text": "", "button_link": "", "look": "ypf", "signoff": "Warm regards,"},
        {"key": "thanks", "label": "Thank you after the event",
         "subject": f"Thank you for joining us at {ev_name}", "preview_text": "It was a pleasure to host you.",
         "eyebrow": "Thank you for coming", "heading": "It was a pleasure to host you",
         "body": f"Dear {{name}},\n\nThank you for joining us at **{ev_name}**. Your presence and your energy made "
                 "the evening what it was.\n\nWe would love to hear how it went for you. It takes about 3 minutes.",
         "button_text": "Share your feedback", "button_link": "https://register.ypfkenya.org/feedback", "look": "ypf",
         "signoff": "With gratitude,"},
        {"key": "update", "label": "General update / announcement",
         "subject": "News from the Young Professionals Forum", "preview_text": "",
         "eyebrow": "YPF update", "heading": "What's new at YPF",
         "body": "Dear {name},\n\n[Write your news here.]\n\n[A second paragraph if you need one.]",
         "button_text": "Learn more", "button_link": "https://ypfkenya.org", "look": "ypf", "signoff": "Warm regards,"},
        {"key": "year_end", "label": "End of year: thank you and festive greetings (plain letter)", "look": "letter",
         "subject": "Thank you for 2026, and season's greetings from YPF",
         "preview_text": "Our thanks for a year of events together, and our warm wishes for Christmas and 2027.",
         "eyebrow": "", "heading": "", "button_text": "", "button_link": "",
         "signoff": "With gratitude and warm wishes,",
         "body": "Dear {name},\n\n"
                 "As 2026 comes to a close, we want to say thank you.\n\n"
                 "To our members, partners, speakers and organisers: every webinar, every gathering and every event "
                 "we held this year happened because of you. You gave your time, your ideas and your energy, and "
                 "you turned up again and again. Many of you also worked behind the scenes, planning, coordinating "
                 "and volunteering so that each event ran well. You are the reason the Young Professionals Forum "
                 "keeps growing as a place where young professionals learn, connect and grow together.\n\n"
                 "Thank you for your commitment to YPF and to the vision we share.\n\n"
                 "As we enter the festive season, we wish you and your loved ones a **Merry Christmas** and a "
                 "**Happy New Year 2027**. We hope the holidays bring you rest, joy and time with the people who "
                 "matter most to you.\n\n"
                 "We are already planning for the year ahead, and there is a lot to look forward to: more events, "
                 "more conversations and more chances to grow together. We can't wait to share it with you.\n\n"
                 "See you in 2027!"},
    ]


def show_page(f, status=200):
    try:
        sender_list, lists = senders(), contact_lists()
    except BrevoError as e:
        return render_template("bulk_email.html", brevo_error=str(e), f=f), 503
    if not f["sender_id"]:
        default = next((s for s in sender_list if re.search(r"no-?reply", s["email"], re.I)), None)
        f["sender_id"] = str((default or (sender_list[0] if sender_list else {})).get("id", ""))
    me = one("select email from users where id = %s", (session["user_id"],))
    return render_template("bulk_email.html", f=f, senders=sender_list, lists=lists, my_email=me["email"],
                           templates=premade_templates(), history=history()), status


def history():
    """The last 100 sends, newest first. None when the table is missing (migration 012 not run yet)."""
    try:
        return all_rows(
            """select id, sent_at, sent_by, sender, subject, list_name, list_count, typed_emails, scheduled_for,
                      campaign_id
                 from email_sends order by sent_at desc limit 100""")
    except psycopg.errors.UndefinedTable:
        return None


def log_send(f, sender, at, campaign_id, typed):
    """Remember who sent what to whom. The email has already gone, so a failure here is only reported."""
    list_name = list_count = None
    if campaign_id:
        try:
            chosen = next((l for l in contact_lists() if str(l["id"]) == f["list_id"]), None)
            list_name, list_count = (chosen["name"], chosen["count"]) if chosen else (None, None)
        except BrevoError:
            pass
    try:
        run("""insert into email_sends (sent_by, sender, subject, list_id, list_name, list_count, typed_emails,
                                        scheduled_for, campaign_id, content)
               values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (session["name"], f"{sender['name']} <{sender['email']}>", f["subject"],
             int(f["list_id"]) if campaign_id else None, list_name, list_count, typed, at, campaign_id,
             json.dumps({k: f[k] for k in FIELDS if k not in ("extra_emails", "sender_id")})))
        return True
    except Exception:
        logging.exception("Could not save the bulk email to email_sends")
        return False


@bp.route("/")
@login_required("admin")
def page():
    return show_page({**{k: "" for k in FIELDS}, "when": "now", "look": "ypf", "signoff": "Warm regards,"})


@bp.route("/", methods=["POST"])
@login_required("admin")
def submit():
    f = {k: request.form.get(k, "").strip() for k in FIELDS}
    action = request.form.get("action")

    if action == "preview":
        first_name = session["name"].split()[0]
        return preview_response(build_email(f, name=escape(first_name), unsubscribe=bool(f["list_id"])))

    errors = check(f, require_recipients=action == "send")
    at, time_error = send_time(f)  # once: checked again later, a time near the 5-minute edge would turn into "now"
    if action == "send" and time_error:
        errors.append(time_error)
    try:
        sender = next((s for s in senders() if str(s["id"]) == f["sender_id"]), None)
    except BrevoError as e:
        errors.append(str(e))
        sender = None
    if sender is None and not errors:
        errors.append("Choose a sender.")
    if errors:
        for error in errors:
            flash(error, "error")
        return show_page(f, 400)

    if action == "test":
        me = one("select email from users where id = %s", (session["user_id"],))["email"]
        try:
            send_html("[Test] " + f["subject"], sender, build_email(f), [me])
        except BrevoError as e:
            flash(f"The test was not sent. {e}", "error")
            return show_page(f, 502)
        flash(f"Test sent to {me}. Check your inbox (and the spam folder).", "success")
        return show_page(f)

    extra, _ = parse_emails(f["extra_emails"])
    if len(extra) > MAX_EXTRA:
        flash(f"Type at most {MAX_EXTRA} addresses. For more, put them on a Brevo list.", "error")
        return show_page(f, 400)
    done, campaign_id, typed = [], None, []
    try:
        if f["list_id"]:
            stamp = datetime.now(EAT).strftime("%d %b %Y %H:%M")
            campaign_id = send_campaign(f"{f['subject']} ({stamp}, sent by {session['name']} from YPF Events)",
                                        f["subject"], sender, build_email(f, unsubscribe=True), int(f["list_id"]),
                                        f["preview_text"], scheduled_at=at)
            done.append(f"the Brevo list (campaign number {campaign_id})")
        if extra:
            send_html(f["subject"], sender, build_email(f), extra, scheduled_at=at)
            typed = extra
            done.append(f"{len(extra)} typed-in address{'es' if len(extra) != 1 else ''}")
    except BrevoError as e:
        sent = (f" It was already {'scheduled' if at else 'sent'} to {done[0]}, so don't send again to the list."
                if done else "")
        flash(f"Sending failed. {e}{sent}", "error")
        if done:
            log_send(f, sender, at, campaign_id, typed)
        return show_page(f, 502)
    if not log_send(f, sender, at, campaign_id, typed):
        flash("The email went out, but it could not be added to the history below. "
              "Run sql/migrations/012_email_sends.sql in Supabase.", "warning")
    if at:
        flash(f"\"{f['subject']}\" is scheduled for {at:%A %d %B %Y at %H:%M} (Kenya time), to {' and '.join(done)}. "
              "A list campaign can be changed or cancelled in Brevo → Campaigns until then.", "success")
    else:
        flash(f"\"{f['subject']}\" is on its way to {' and '.join(done)}. Brevo delivers it over the next few minutes.",
              "success")
    return redirect(url_for("bulk_email.page"))


@bp.route("/sent/<int:send_id>")
@login_required("admin")
def view_sent(send_id):
    """The email exactly as it was sent, opened from the history."""
    row = one("select content, list_id from email_sends where id = %s", (send_id,))
    if not row:
        abort(404)
    content = {k: row["content"].get(k, "") for k in FIELDS}
    return preview_response(build_email(content, name="friend", unsubscribe=bool(row["list_id"])))


def preview_response(html):
    """The email as a page of its own for the Preview tab. Its images come from ypfkenya.org, so allow https images."""
    response = make_response(html)
    response.headers["Content-Security-Policy"] = (
        "default-src 'none'; img-src https: data:; style-src 'unsafe-inline'; frame-ancestors 'none'; form-action 'none'"
    )
    return response
