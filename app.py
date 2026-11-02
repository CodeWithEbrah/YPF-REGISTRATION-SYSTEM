"""YPF Events Registration & Check-in System.

Vercel finds the Flask `app` in this file and runs it as one serverless function.
Locally: `python app.py`, then open http://localhost:5000
"""
import os
from datetime import datetime, timedelta

from flask import Flask, abort, redirect, request, session, url_for
from markupsafe import Markup

from auth import bp as auth_bp, check_csrf, csrf_token
from brevo import retry_failed_syncs
from db import close_db, run
from helpers import EAT, eat, load_env_file, message
from routes.admin import bp as admin_bp
from routes.gate import bp as gate_bp
from routes.register import bp as register_bp

load_env_file()  # local development only; on Vercel the variables come from the project settings

# Static files (CSS, JS) live in public/ and are served by Vercel directly, not by Flask.
app = Flask(__name__, static_folder=None)
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY"),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("VERCEL") == "1",  # HTTPS-only cookie when running on Vercel
    PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
    MAX_CONTENT_LENGTH=4 * 1024 * 1024,  # Vercel refuses request bodies over 4.5 MB anyway
)
app.jinja_env.filters["eat"] = eat
app.jinja_env.globals["csrf_token"] = csrf_token
app.jinja_env.globals["now"] = lambda: datetime.now(EAT)
# {{ icon("search") }} draws a line icon from public/icons.svg
app.jinja_env.globals["icon"] = lambda name, cls="": Markup(
    f'<svg class="icon {cls}" aria-hidden="true"><use href="/icons.svg#{name}"/></svg>'
)
REQUIRED_SETTINGS = ["DATABASE_URL", "SECRET_KEY", "TOKEN_SECRET", "BASE_URL"]


@app.before_request
def check_settings():
    """Say clearly which setting is missing instead of failing later with a vague error."""
    missing = [name for name in REQUIRED_SETTINGS if not os.environ.get(name)]
    if missing:
        return message("Setup not finished",
                       f"These settings are missing on the server: {', '.join(missing)}. "
                       "Add them in Vercel → Settings → Environment Variables, then redeploy.", 500)


app.before_request(check_csrf)
app.teardown_appcontext(close_db)

app.register_blueprint(auth_bp)
app.register_blueprint(register_bp)
app.register_blueprint(admin_bp)
app.register_blueprint(gate_bp)


@app.route("/")
def home():
    if "user_id" not in session:
        return redirect(url_for("auth.login"))
    return redirect(url_for("admin.home" if session["role"] == "admin" else "gate.home"))


@app.route("/cron/daily")
def cron_daily():
    """Run once a day by Vercel Cron (see vercel.json): retry failed Brevo syncs and tidy up."""
    secret = os.environ.get("CRON_SECRET")
    if not secret or request.headers.get("Authorization") != f"Bearer {secret}":
        abort(401)
    synced, tried = retry_failed_syncs()
    run("delete from rate_limits where window_start < now() - interval '1 day'")
    return {"brevo_synced": synced, "brevo_tried": tried}


ERRORS = {
    400: ("Something was not right", "Please go back, refresh the page and try again."),
    401: ("Not allowed", "You are not allowed to do this."),
    403: ("Not allowed", "Your account is not allowed to open this page."),
    404: ("Page not found", "This page does not exist. Please check the address."),
    429: ("Too many attempts", "Please wait 10 minutes and try again."),
    500: ("Something went wrong", "Sorry, something went wrong on our side. Please try again in a minute. "
                                  "If it keeps happening, contact YPF."),
}


@app.errorhandler(400)
@app.errorhandler(401)
@app.errorhandler(403)
@app.errorhandler(404)
@app.errorhandler(429)
@app.errorhandler(500)
def show_error(error):
    title, text = ERRORS[error.code]
    if error.code == 400 and error.description and "expired" in error.description:
        text = error.description
    return message(title, text, error.code)


if __name__ == "__main__":
    from flask import send_from_directory

    # On Vercel the CDN serves public/; locally Flask does it.
    app.add_url_rule("/<path:filename>", "public", lambda filename: send_from_directory("public", filename))
    app.run(debug=True)
