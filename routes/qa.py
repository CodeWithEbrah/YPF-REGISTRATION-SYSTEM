"""Live Q&A pad for guests: /qa/<code>. No login: the link (or QR code) opens this one pad and nothing else.

Pages check for changes every second or two (Vercel can't keep live connections open), and each guest's
question is saved while they type, so everyone sees it appear as it is written.
"""
import time

from flask import Blueprint, abort, jsonify, render_template, request, session

from auth import client_ip
from db import all_rows, one, over_limit
from helpers import clean_poster_name, clean_question, eat, hash_token, message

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
    p = find_pad(code)
    if not p["is_open"] and session.get("role") != "admin":
        return jsonify(open=False, entries=[], version=0, now=time.time())
    since = request.args.get("since", default=0, type=int)
    rows = all_rows(
        """select id, author, body, status, version,
                  extract(epoch from updated_at)::float as updated, extract(epoch from sent_at)::float as sent
             from qa_entries
            where pad_id = %(pad)s and version > %(since)s
              -- the first load skips removed questions and abandoned drafts
              and (%(since)s > 0 or status = 'sent' or (status = 'typing' and updated_at > now() - interval '30 seconds'))
            order by version""",
        {"pad": p["id"], "since": since},
    )
    return jsonify(open=p["is_open"], now=time.time(), version=rows[-1]["version"] if rows else since, entries=rows)


@bp.route("/qa/<code>/type", methods=["POST"])
def type_question(code):
    """Save the guest's question as they type (send=1 posts it). Only the device that started a draft can change it."""
    p = find_pad(code)
    if not p["is_open"]:
        return jsonify(error="This Q&A has closed."), 403
    token = request.form.get("token", "")
    if not 20 <= len(token) <= 100:
        abort(400)
    # Per device about one save a second; per network much more, as a whole hall may share the venue Wi-Fi.
    if over_limit("qa:" + hash_token(token), 900) or over_limit("qa-ip:" + client_ip(), 20000):
        return jsonify(error="You are typing very fast. Please wait a moment."), 429
    text, problem = clean_question(request.form.get("text"))
    if problem:
        return jsonify(error=problem), 400
    typed_name = request.form.get("name", "").strip()
    name = clean_poster_name(typed_name) if typed_name else ""
    if name is None:
        return jsonify(error="Please use letters only in your name – no numbers, links or symbols."), 400
    status = "removed" if not text else "sent" if request.form.get("send") == "1" else "typing"

    entry_id = request.form.get("id", type=int)
    if entry_id:
        row = one(
            """update qa_entries set body = %s, author = %s, status = %s, updated_at = now(),
                      sent_at = case when %s = 'sent' then now() end, version = nextval('qa_version')
                where id = %s and pad_id = %s and token_hash = %s and status = 'typing' returning id""",
            (text, name, status, status, entry_id, p["id"], hash_token(token)),
        )
    elif text:
        row = one(
            """insert into qa_entries (pad_id, author, token_hash, body, status, sent_at)
               values (%s, %s, %s, %s, %s, case when %s = 'sent' then now() end) returning id""",
            (p["id"], name, hash_token(token), text, status, status),
        )
    else:
        row = None
    # The page keeps the id only while it is still a draft; after sending (or if the admin removed it) it starts afresh.
    return jsonify(id=row["id"] if row and status == "typing" else None, status=status if row else None)
