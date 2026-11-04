"""Login for admins and staff, page protection, and protection against forged form posts."""
import hashlib
import secrets
import time
from functools import wraps

from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from db import add_failure, is_blocked, one, run

bp = Blueprint("auth", __name__)
DUMMY_HASH = generate_password_hash("not-a-real-password")
IDLE_LIMIT = 30 * 60  # log out after 30 minutes without activity
BACKGROUND_ENDPOINTS = {"gate.live_counts"}  # automatic refreshes are not someone using the system


def safe_next(target, fallback="admin.home"):
    """Only follow local paths (never another website) after login or a button press."""
    if target.startswith("/") and not target.startswith("//") and "\\" not in target:
        return target
    return url_for(fallback)


def client_ip():
    # Vercel puts the visitor's real address in x-real-ip.
    return request.headers.get("x-real-ip") or request.remote_addr or "unknown"


def login_required(role=None):
    """Protect a page. role="admin" allows admins only; no role allows admins and staff."""
    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            if "user_id" not in session:
                return redirect(url_for("auth.login", next=request.path))
            now = time.time()
            if now - session.get("seen", now) > IDLE_LIMIT:
                session.clear()
                flash("You were logged out after 30 minutes without activity. Please log in again.", "warning")
                return redirect(url_for("auth.login", next=request.path))
            if request.endpoint not in BACKGROUND_ENDPOINTS:
                session["seen"] = now
            # Re-check the account each time, so a deactivated account stops working straight away.
            user = one("select role, active, must_change_password, password_hash from users where id = %s",
                       (session["user_id"],))
            # A password change or reset ends every other session (e.g. a stolen login) on its next click.
            if not user or not user["active"] or session.get("pw") != password_marker(user["password_hash"]):
                session.clear()
                return redirect(url_for("auth.login"))
            session["role"] = user["role"]
            # Someone still using a one-time code must choose their own password before anything else.
            if user["must_change_password"] and request.endpoint != "auth.change_password":
                return redirect(url_for("auth.change_password"))
            if role and session.get("role") != role:
                abort(403)
            return view(*args, **kwargs)
        return wrapper
    return decorator


def password_marker(password_hash):
    """A short fingerprint of the current password, kept in the session. It changes whenever the password does."""
    return hashlib.sha256(password_hash.encode()).hexdigest()[:16]


def csrf_token():
    """A per-session secret put in every staff/admin form, so other websites cannot post forms as you."""
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    return session["csrf"]


def check_csrf():
    """Runs before every request. Only logged-in POSTs need the check (guest pages are protected by their link)."""
    if request.method == "POST" and "user_id" in session and request.blueprint not in ("register", "qa"):
        sent = request.form.get("csrf") or request.headers.get("X-CSRF", "")
        if not sent or not secrets.compare_digest(sent, session.get("csrf", "")):
            abort(400, "This form has expired. Please go back, refresh the page and try again.")


@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        # Limit wrong attempts per network and per account (guessing one account from many networks).
        key, account_key = "login:" + client_ip(), "login-account:" + email
        if is_blocked(key, limit=10) or is_blocked(account_key, limit=20):
            flash("Too many wrong attempts. Please wait 10 minutes and try again.", "error")
            return render_template("login.html"), 429
        user = one("select * from users where email = %s and active", (email,))
        # Check a password even for unknown emails, so response time doesn't reveal which emails have accounts.
        typed = request.form.get("password", "")
        password_ok = check_password_hash(user["password_hash"] if user else DUMMY_HASH, typed)
        if user and not password_ok and user["must_change_password"]:
            # One-time codes are capital letters; accept them typed in small letters or with spaces too.
            password_ok = check_password_hash(user["password_hash"], typed.strip().upper())
        if user and password_ok:
            session.clear()
            session.permanent = True
            session.update(user_id=user["id"], name=user["name"], role=user["role"], seen=time.time(),
                           pw=password_marker(user["password_hash"]))
            return redirect(safe_next(request.args.get("next", "")))
        add_failure(key)
        add_failure(account_key)
        flash("Wrong email or password.", "error")
    return render_template("login.html")


@bp.route("/account/password", methods=["GET", "POST"])
@login_required()
def change_password():
    """Choose a new password. Required after logging in with a one-time code; also open to anyone any time."""
    user = one("select password_hash, must_change_password from users where id = %s", (session["user_id"],))
    if request.method == "POST":
        key = "password:" + client_ip()
        current = request.form.get("current", "")
        new = request.form.get("new", "")
        current_ok = check_password_hash(user["password_hash"], current) or (
            user["must_change_password"] and check_password_hash(user["password_hash"], current.strip().upper()))
        if is_blocked(key, limit=10):
            flash("Too many wrong attempts. Please wait 10 minutes and try again.", "error")
        elif not current_ok:
            add_failure(key)
            flash("The current password or one-time code is not correct.", "error")
        elif len(new) < 10:
            flash("The new password must be at least 10 characters.", "error")
        elif new != request.form.get("confirm", ""):
            flash("The two new passwords are different. Please type them again.", "error")
        elif check_password_hash(user["password_hash"], new):
            flash("Please choose a password different from the current one.", "error")
        else:
            new_hash = generate_password_hash(new)
            run("update users set password_hash = %s, must_change_password = false where id = %s",
                (new_hash, session["user_id"]))
            session["pw"] = password_marker(new_hash)  # this session stays logged in; all others are ended
            flash("Your new password is saved.", "success")
            return redirect(url_for("admin.home"))
    return render_template("change_password.html", first_time=user["must_change_password"])


@bp.route("/account/ping")
@login_required()
def ping():
    """Called by the browser while someone is clicking or typing, so reading a page counts as activity."""
    return "", 204


@bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("auth.login"))
