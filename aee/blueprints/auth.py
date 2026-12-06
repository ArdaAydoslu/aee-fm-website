import sqlite3

from flask import Blueprint, abort, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from ..db import get_db
from ..security import limiter, safe_next
from ..services.common import EMAIL_RE, username_problem

bp = Blueprint("auth", __name__)
DUMMY_HASH = generate_password_hash("not-a-real-password")


@bp.route("/register", methods=["GET", "POST"])
def register():
    if g.user:
        return redirect(url_for("public.feed"))
    if request.method == "POST":
        ip = request.remote_addr or "?"
        if limiter.blocked(f"reg:{ip}", 10, 3600):
            abort(429, "Too many registrations from this address. Try again later.")
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip()
        pw, pw2 = request.form.get("password", ""), request.form.get("password2", "")
        error = username_problem(username)
        if not error and not EMAIL_RE.match(email):
            error = "Enter a valid email address."
        if not error and not (8 <= len(pw) <= 128):
            error = "Password must be 8–128 characters."
        if not error and pw != pw2:
            error = "Passwords do not match."
        db = get_db()
        managed = request.form.get("managed_club_id", "")
        club_id = int(managed) if managed.isascii() and managed.isdigit() and len(managed) < 10 else None
        if managed and (not club_id or not db.execute("SELECT 1 FROM clubs WHERE id=?", (club_id,)).fetchone()):
            error = "Select a valid managed club."
        if not error:
            try:
                with db:
                    cur = db.execute("INSERT INTO users (username, email, password_hash, managed_club_id) VALUES (?,?,?,?)",
                                     (username, email, generate_password_hash(pw), club_id))
                    official = db.execute("SELECT id FROM users WHERE role = 'official'").fetchone()
                    if official:
                        db.execute("INSERT INTO follows (follower_id, followee_id) VALUES (?,?)", (cur.lastrowid, official["id"]))
            except sqlite3.IntegrityError:
                error = "That username or email is already registered."
            else:
                limiter.hit(f"reg:{ip}", 3600)
                session.clear()
                session["uid"] = cur.lastrowid
                session.permanent = True
                flash("Welcome to AEE!", "ok")
                return redirect(url_for("public.feed"))
        flash(error, "error")
    return render_template("auth_register.html", clubs=get_db().execute("SELECT * FROM clubs ORDER BY name").fetchall())


@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        ident = request.form.get("identifier", "").strip()
        pw = request.form.get("password", "")
        key = f"login:{request.remote_addr}:{ident.lower()}"
        if limiter.blocked(key, 5, 600):
            abort(429, "Too many failed attempts. Wait ten minutes and try again.")
        u = get_db().execute("SELECT * FROM users WHERE (username = ? OR email = ?) AND is_active = 1 AND role != 'official'",
                             (ident, ident)).fetchone()
        ok = check_password_hash(u["password_hash"] if u else DUMMY_HASH, pw)
        if u and ok:
            limiter.reset(key)
            session.clear()  # prevents session fixation
            session["uid"] = u["id"]
            session.permanent = True
            return redirect(safe_next(request.args.get("next")))
        limiter.hit(key, 600)
        flash("Invalid username/email or password.", "error")
    return render_template("auth_login.html")


@bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("public.feed"))
