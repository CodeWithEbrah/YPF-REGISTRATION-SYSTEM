"""Feedback after an event: the public form (/feedback), the admin's results page, and the thank-you email
sent automatically the morning after the event with a link to the form."""
import csv
import io
import json
import os
from urllib.parse import urlencode

from flask import Blueprint, Response, abort, current_app, render_template, request

from auth import client_ip, login_required
from brevo import BrevoError, send_template_batch
from db import all_rows, get_db, one, over_limit, run
from helpers import clean_email, eat, message
from routes.admin import spreadsheet_safe

bp = Blueprint("feedback", __name__)

RATING = ["Excellent", "Very good", "Good", "Fair", "Poor"]
YES_SOME_NO = ["Yes", "To some extent", "No"]
FOCUS_AREAS = [
    "Career development and mentorship", "Entrepreneurship and business development",
    "Financial literacy and investment", "Leadership and personal development",
    "Spiritual growth and faith at work", "Networking and collaboration", "Technology and innovation", "Other",
]

# The form, section by section. kind: choice (pick one), multi (pick any), short (one line), long (paragraph).
# Answers are saved under each key, so change wording freely but never reuse a key for a different question.
SECTIONS = [
    ("Your experience", [
        {"key": "overall", "kind": "choice", "options": RATING, "required": True,
         "label": "How would you rate your overall experience at the event?"},
        {"key": "expectations", "kind": "choice", "options": ["Yes, completely", "To some extent", "No"], "required": True,
         "label": "Did the event meet your expectations?"},
        {"key": "organisation", "kind": "choice", "options": RATING,
         "label": "How would you rate the organisation and coordination of the event?"},
        {"key": "venue", "kind": "choice", "options": RATING, "label": "How would you rate the venue?"},
        {"key": "timing", "kind": "choice", "options": RATING, "label": "How would you rate the time management?"},
        {"key": "networking", "kind": "choice", "options": YES_SOME_NO,
         "label": "Did the event give you enough opportunities to network and connect with other young professionals?"},
    ]),
    ("Highlights", [
        {"key": "enjoyed", "kind": "short", "label": "Which session or activity did you enjoy most?"},
        {"key": "takeaway", "kind": "long", "label": "What is your biggest takeaway from the event?"},
    ]),
    ("Looking ahead", [
        {"key": "improve", "kind": "long", "label": "Which areas do you think need improvement?"},
        {"key": "focus", "kind": "multi", "options": FOCUS_AREAS, "hint": "Choose all that apply.",
         "label": "Which areas would you like future YPF gatherings to focus on?"},
        {"key": "suggestions", "kind": "long",
         "label": "What topics, activities or other suggestions do you have for the next YPF Dinner?"},
        {"key": "recommend", "kind": "choice", "options": ["Definitely", "Probably", "Not sure", "No"], "required": True,
         "label": "Would you attend, or recommend to others, another Young Professionals Forum event?"},
    ]),
]
QUESTIONS = [q for _, questions in SECTIONS for q in questions]
MAX_LENGTH = {"short": 200, "long": 2000}


def clean_feedback(form):
    """Check a posted form. Returns (name, email, answers, errors); answers keeps what was typed, for showing again."""
    name = " ".join(form.get("name", "").split())
    email = clean_email(form.get("email"))
    answers, errors = {}, {}
    if not 2 <= len(name) <= 100:
        errors["name"] = "Please enter your full name."
    if not email:
        errors["email"] = "Please enter a valid email address."
    for q in QUESTIONS:
        key = q["key"]
        if q["kind"] == "multi":
            picked = [o for o in q["options"] if o in form.getlist(key)]  # only real options, in the form's order
            other = " ".join(form.get(key + "_other", "").split())[:MAX_LENGTH["short"]]
            if picked:
                answers[key] = picked
            if other and "Other" in picked:
                answers[key + "_other"] = other
        elif q["kind"] == "choice":
            if form.get(key) in q["options"]:
                answers[key] = form[key]
        else:
            text = form.get(key, "").strip()
            if len(text) > MAX_LENGTH[q["kind"]]:
                errors[key] = f"Please keep this under {MAX_LENGTH[q['kind']]} characters."
            if text:
                answers[key] = text[:MAX_LENGTH[q["kind"]]]
        if q.get("required") and key not in answers:
            errors[key] = "Please choose an answer."
    return name, email, answers, errors


def feedback_event():
    """The event the form is about: the latest real event that has already taken place (East Africa Time)."""
    return one("""select * from events where not is_test and date <= (now() at time zone 'Africa/Nairobi')::date
                  order by date desc, id desc limit 1""")


def feedback_link(name="", email=""):
    """The form's address. With a name and email they are filled in already (each guest can still change them)."""
    base = os.environ["BASE_URL"].rstrip("/") + "/feedback"
    return f"{base}?{urlencode({'name': name, 'email': email})}" if email else base


SAVED_AT = "%d %b at %I:%M %p"
NAME_MISMATCH = ("Feedback from this email has already been sent under another name. "
                 "Enter the same full name you used before to see and change your answers.")


def same_name(a, b):
    return " ".join(a.split()).casefold() == " ".join(b.split()).casefold()


def earlier_response(event_id, name, email):
    """A person's earlier answers. Returns (status, row): status is none, found or name_mismatch.
    Name and email together open them, so nobody can read or replace another person's answers with an email alone."""
    email = clean_email(email)
    row = one("select name, answers, submitted_at from event_feedback where event_id = %s and email = %s",
              (event_id, email)) if email else None
    if not row:
        return "none", None
    return ("found", row) if same_name(row["name"], name) else ("name_mismatch", None)


@bp.route("/feedback", methods=["GET", "POST"])
def form_page():
    event = feedback_event()
    if not event:
        return message("Feedback is not open", "There is no event to give feedback on yet.", ok=False)
    name, email, answers, errors = request.args.get("name", ""), request.args.get("email", ""), {}, {}
    editing = None  # when the person already sent the form: the time they last saved it
    if request.method == "GET" and email:  # the link in the thank-you email carries name and email
        _, row = earlier_response(event["id"], name, email)
        if row:
            answers, editing = row["answers"], eat(row["submitted_at"], SAVED_AT)
    if request.method == "POST":
        if over_limit({"feedback:" + client_ip(): 30}):  # a whole office may share one network
            return message("Too many attempts", "Please wait 10 minutes and try again.", 429)
        if request.form.get("website"):  # a hidden field only robots fill in
            return thank_you(False)
        name, email, answers, errors = clean_feedback(request.form)
        if not errors:
            # One response per email: a new one is added, the same person's earlier one is changed, and someone
            # else's (same email, another name) is left alone. One statement, so two quick presses can't add two.
            saved = one("""insert into event_feedback (event_id, name, email, answers) values (%s, %s, %s, %s)
                           on conflict (event_id, email) do update
                              set name = excluded.name, answers = excluded.answers, submitted_at = now()
                            where lower(event_feedback.name) = lower(excluded.name)
                        returning (xmax <> 0) as changed""",  # xmax is set when an existing row was updated
                        (event["id"], name, email, json.dumps(answers)))
            if saved:
                return thank_you(saved["changed"])
            errors["name"] = NAME_MISMATCH
        else:
            email = request.form.get("email", "")  # show what was typed, even if it is not valid
        editing = request.form.get("editing") or None
    return render_template("feedback.html", event=event, sections=SECTIONS, name=name, email=email,
                           answers=answers, errors=errors, editing=editing), (400 if errors else 200)


@bp.route("/feedback/find")
def find():
    """Called by the form once name and email are typed: the person's earlier answers, if they already sent it."""
    event = feedback_event() or abort(404)
    if over_limit({"feedback-find:" + client_ip(): 100}):
        return {"status": "none"}
    status, row = earlier_response(event["id"], request.args.get("name", ""), request.args.get("email", ""))
    if not row:
        return {"status": status}
    return {"status": status, "answers": row["answers"], "saved": eat(row["submitted_at"], SAVED_AT)}


def thank_you(changed):
    if changed:
        return message("Your changes are saved",
                       "Thank you. Your updated answers have replaced the ones you sent before.")
    return message("Thank you for your feedback!",
                   "Your answers have been sent to the YPF team. They help us make the next gathering even better. "
                   "To change them later, open the form again and enter the same name and email.")


# --- Admin: results ---

def responses(event_id):
    return all_rows("select * from event_feedback where event_id = %s order by submitted_at desc", (event_id,))


def chosen_event():
    event_id = request.args.get("event", type=int)
    return (one("select * from events where id = %s", (event_id,)) if event_id else feedback_event()) or \
        one("select * from events order by date desc limit 1")


@bp.route("/admin/feedback")
@login_required("admin")
def results():
    event = chosen_event()
    if not event:
        return render_template("feedback_admin.html", event=None)
    rows = responses(event["id"])
    summary = []
    for q in QUESTIONS:
        if q["kind"] in ("choice", "multi"):
            counts = {o: 0 for o in q["options"]}
            for r in rows:
                picked = r["answers"].get(q["key"])
                for o in picked if isinstance(picked, list) else [picked] if picked else []:
                    counts[o] = counts.get(o, 0) + 1
            answered = sum(1 for r in rows if r["answers"].get(q["key"]))
            summary.append({"q": q, "answered": answered,
                            "counts": [(o, n, round(100 * n / answered) if answered else 0) for o, n in counts.items()]})
    # Each written question with everyone's answer to it, so they can be read side by side.
    written = [{"q": q, "answers": [(r["name"], r["answers"][q["key"]]) for r in rows if r["answers"].get(q["key"])]}
               for q in QUESTIONS if q["kind"] in ("short", "long")]
    others = [(r["name"], r["answers"]["focus_other"]) for r in rows if r["answers"].get("focus_other")]
    if others:
        written.append({"q": {"label": "Other areas to focus on (from “Other”)"}, "answers": others})
    thanks = one("""select count(*) filter (where thanks_sent_at is not null) as sent,
                           count(*) filter (where status = 'checked_in' and not is_group
                                              and coalesce(t.email, a.email) is not null) as attended
                      from tickets t left join attendees a on a.id = t.attendee_id where t.event_id = %s""",
                 (event["id"],))
    events = all_rows("""select e.id, e.name, e.date, count(f.id) as responses from events e
                           left join event_feedback f on f.event_id = e.id group by e.id order by e.date desc""")
    return render_template("feedback_admin.html", event=event, events=events, rows=rows, summary=summary, written=written,
                           questions=QUESTIONS, thanks=thanks, link=feedback_link(),
                           is_form_event=(feedback_event() or {}).get("id") == event["id"])


@bp.route("/admin/feedback.csv")
@login_required("admin")
def export():
    event = chosen_event() or abort(404)
    out = io.StringIO()
    out.write("﻿")  # lets Excel read accents and emoji correctly
    writer = csv.writer(out)
    writer.writerow(["Submitted (EAT)", "Name", "Email"] + [q["label"] for q in QUESTIONS] + ["Other focus area"])
    for r in responses(event["id"]):
        a = r["answers"]
        cells = ["; ".join(a.get(q["key"], [])) if q["kind"] == "multi" else a.get(q["key"], "") for q in QUESTIONS]
        writer.writerow([eat(r["submitted_at"]), spreadsheet_safe(r["name"]), spreadsheet_safe(r["email"])]
                        + [spreadsheet_safe(c) for c in cells] + [spreadsheet_safe(a.get("focus_other", ""))])
    filename = f"feedback-{event['date']}.csv"
    return Response(out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


# --- The thank-you email, sent by the daily job at 7 AM (see /cron/thanks in app.py) ---

THANKS_PER_RUN = 250  # Brevo's free plan sends 300 emails a day in all; anyone left over gets theirs the next morning


def send_thanks():
    """Email every checked-in guest of an event held in the last 3 days, once. Returns how many were sent.

    The guests are claimed first (thanks_sent_at), so two runs can never email the same person;
    if Brevo refuses, the claim is released and the next run tries again.
    """
    if not os.environ.get("BREVO_THANKS_TEMPLATE_ID", "").isdigit():
        return 0  # no template yet: nothing is claimed, so nothing is lost
    with get_db().transaction():
        guests = all_rows(
            """update tickets set thanks_sent_at = now()
                where id in (
                      select t.id from tickets t join events e on e.id = t.event_id
                             left join attendees a on a.id = t.attendee_id
                       where t.status = 'checked_in' and t.thanks_sent_at is null and not t.is_group and not e.is_test
                         and coalesce(t.email, a.email) is not null
                         and e.date between (now() at time zone 'Africa/Nairobi')::date - 3
                                        and (now() at time zone 'Africa/Nairobi')::date - 1
                       order by t.checked_in_at limit %s
                         for update of t skip locked)
            returning id""",
            (THANKS_PER_RUN,),
        )
    if not guests:
        return 0
    details = {r["id"]: r for r in all_rows(
        """select t.id, coalesce(a.name, t.name) as name, coalesce(t.email, a.email) as email, e.name as event
             from tickets t join events e on e.id = t.event_id left join attendees a on a.id = t.attendee_id
            where t.id = any(%s)""", ([g["id"] for g in guests],))}
    recipients = [(d["email"], d["name"], {"NAME": d["name"], "EVENT": d["event"],
                                           "LINK": feedback_link(d["name"], d["email"])})
                  for d in details.values()]
    try:
        send_template_batch("BREVO_THANKS_TEMPLATE_ID", recipients, timeout=30)
    except BrevoError as e:
        run("update tickets set thanks_sent_at = null where id = any(%s)", (list(details),))
        current_app.logger.warning("Thank-you emails failed: %s", e)
        raise
    return len(recipients)
