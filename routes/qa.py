"""Live Q&A pad for guests: /qa/<code>. No login: the link (or QR code) opens this one pad and nothing else.

Pages check for changes every second or two (Vercel can't keep live connections open), and each guest's
question is saved while they type, so everyone sees it appear as it is written.
"""
from flask import Blueprint, abort, current_app, jsonify, render_template, request, session

from auth import client_ip
from db import all_rows, one, over_limit
from helpers import clean_question, eat, hash_token, message

bp = Blueprint("qa", __name__)


def find_pad(code):
    return one("""select q.*, e.name as event_name,
                         now() between q.opens_at and q.closes_at as is_open, now() < q.opens_at as not_yet
                    from qa_pads q join events e on e.id = q.event_id where q.code = %s""", (code,)) or abort(404)


@bp.route("/qa/<code>")
def pad(code):
    p = find_pad(code)
    if p["not_yet"]:
        return message("Not open yet", f"Questions for {p['title']} open on {eat(p['opens_at'])} (EAT). "
                                       "Please scan the code again then.", ok=False)
    if not p["is_open"]:
        return message("Questions closed", f"{p['title']} has closed. Thank you for taking part!", ok=False)
    return render_template("qa.html", p=p)


@bp.route("/qa/<code>/feed")
def feed(code):
    """Questions changed since version `since`. Guests get nothing once the pad closes; the admin's screen still does."""
    since = request.args.get("since", default=0, type=int)
    rows = all_rows(  # one query: the pad's state and the changes together
        """with p as (select id, now() between opens_at and closes_at as is_open, display, shown_entry
                        from qa_pads where code = %(code)s)
           select p.is_open, p.display, p.shown_entry, extract(epoch from now())::float as now,
                  e.id, e.body, e.status, e.version,
                  extract(epoch from e.updated_at)::float as updated, extract(epoch from e.sent_at)::float as sent
             from p left join qa_entries e
               on e.pad_id = p.id
              -- saves can commit out of order (a lower number appears after a higher one), so also repeat
              -- anything changed in the last 2 seconds; the page stores entries by id, so repeats are harmless
              and (e.version > %(since)s or (%(since)s > 0 and e.updated_at > now() - interval '2 seconds'))
              -- the first load skips removed questions and abandoned drafts
              and (%(since)s > 0 or e.status = 'sent' or (e.status = 'typing' and e.updated_at > now() - interval '30 seconds'))
            order by e.version""",
        {"code": code, "since": since},
    )
    if not rows:
        abort(404)
    is_open, now = rows[0]["is_open"], rows[0]["now"]
    if not is_open and session.get("role") != "admin":
        return jsonify(open=False, entries=[], version=0, now=now)
    entries = [{k: r[k] for k in ENTRY_FIELDS} for r in rows if r["id"] is not None]
    response = jsonify(open=is_open, now=now, version=max([since] + [e["version"] for e in entries]), entries=entries,
                       display=rows[0]["display"], shown=rows[0]["shown_entry"])
    # Guests who are up to date all ask for the same address, so Vercel's CDN can answer them for a second without
    # running this code: the cost stays about the same for 20 or 2,000 phones. Never for anyone logged in (their
    # response carries their login cookie) and never once closed (guests and the admin then get different answers).
    if is_open and current_app.config["SESSION_COOKIE_NAME"] not in request.cookies:
        response.headers["Cache-Control"] = "public, max-age=0, s-maxage=1"
    return response


ENTRY_FIELDS = ("id", "body", "status", "version", "updated", "sent")


@bp.route("/qa/<code>/type", methods=["POST"])
def type_question(code):
    """Save the guest's question as they type (send=1 posts it). Only the device that started a draft can change it."""
    token = request.form.get("token", "")
    if not 20 <= len(token) <= 100:
        abort(400)
    text, problem = clean_question(request.form.get("text"))
    if problem:
        return jsonify(error=problem), 400
    # Per device about three saves a second; per network much more, as a whole hall may share the venue Wi-Fi
    # (or one mobile-network address): 100 people typing at once make about 150 saves a second.
    if over_limit({"qa:" + hash_token(token): 2000, "qa-ip:" + client_ip(): 200000}):
        return jsonify(error="You are typing very fast. Please wait a moment."), 429
    status = "removed" if not text else "sent" if request.form.get("send") == "1" else "typing"
    values = {"code": code, "text": text, "status": status, "token": hash_token(token), "id": request.form.get("id", type=int)}

    # Each save is one query that also checks the pad is open right now.
    row = None
    if values["id"]:
        row = one(
            """update qa_entries e set body = %(text)s, status = %(status)s, updated_at = now(),
                      sent_at = case when %(status)s = 'sent' then now() end, version = nextval('qa_version')
                 from qa_pads q
                where q.code = %(code)s and now() between q.opens_at and q.closes_at and e.pad_id = q.id
                  and e.id = %(id)s and e.token_hash = %(token)s and e.status = 'typing'
            returning e.id""", values)
    if not row and text:  # a new question, or the old draft can no longer be changed (e.g. the admin removed it)
        # Devices are made-up codes, so count new questions per network too: a script can't flood the big screen.
        # A full hall starts far fewer than 600 questions in 10 minutes.
        if over_limit({"qa-new:" + client_ip(): 600}):
            return jsonify(error="Too many questions from this network. Please wait a few minutes."), 429
        row = one(
            """insert into qa_entries (pad_id, token_hash, body, status, sent_at)
               select id, %(token)s, %(text)s, %(status)s, case when %(status)s = 'sent' then now() end
                 from qa_pads where code = %(code)s and now() between opens_at and closes_at
            returning id""", values)
    if status == "sent" and not row:
        return jsonify(error="Your question could not be sent – the Q&A may have closed. Please refresh the page."), 409
    # The page keeps the id only while it is still a draft; after sending (or if the admin removed it) it starts afresh.
    return jsonify(id=row["id"] if row and status == "typing" else None, status=status if row else None)
