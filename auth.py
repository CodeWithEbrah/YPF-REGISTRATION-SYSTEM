"""Login for admins and staff, page protection, and protection against forged form posts."""
import secrets
from functools import wraps

from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from db import add_failure, is_blocked, one

bp = Blueprint("auth", __name__)
DUMMY_HASH = generate_password_hash("not-a-real-password")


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
            # Re-check the account each time, so a deactivated account stops working straight away.
            user = one("select role, active from users where id = %s", (session["user_id"],))
            if not user or not user["active"]:
                session.clear()
                return redirect(url_for("auth.login"))
            session["role"] = user["role"]
            if role and session.get("role") != role:
                abort(403)
            return view(*args, **kwargs)
        return wrapper
    return decorator


def csrf_token():
    """A per-session secret put in every staff/admin form, so other websites cannot post forms as you."""
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    return session["csrf"]


def check_csrf():
    """Runs before every request. Only logged-in POSTs need the check (the guest form is protected by its link)."""
    if request.method == "POST" and "user_id" in session and request.blueprint != "register":
        sent = request.form.get("csrf") or request.headers.get("X-CSRF", "")
        if not secrets.compare_digest(sent, session.get("csrf", "")):
            abort(400, "This form has expired. Please go back, refresh the page and try again.")


@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        key = "login:" + client_ip()
        if is_blocked(key, limit=10):
            flash("Too many wrong attempts. Please wait 10 minutes and try again.", "error")
            return render_template("login.html"), 429
        email = request.form.get("email", "").strip().lower()
        user = one("select * from users where email = %s and active", (email,))
        # Check a password even for unknown emails, so response time doesn't reveal which emails have accounts.
        password_ok = check_password_hash(user["password_hash"] if user else DUMMY_HASH, request.form.get("password", ""))
        if user and password_ok:
            session.clear()
            session.permanent = True
            session.update(user_id=user["id"], name=user["name"], role=user["role"])
            return redirect(safe_next(request.args.get("next", "")))
        add_failure(key)
        flash("Wrong email or password.", "error")
    return render_template("login.html")


@bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("auth.login"))
