import sqlite3

from flask import Blueprint, abort, flash, g, jsonify, redirect, render_template, request, url_for

from ..db import get_db
from ..security import UploadError, login_required, safe_next, save_image
from ..services.common import ValidationError, audit, clean_text

bp = Blueprint("social", __name__)


def back(default="public.feed", **kw):
    nxt = request.form.get("next")
    return redirect(safe_next(nxt) if nxt else url_for(default, **kw))


def wants_json():
    return request.headers.get("X-Requested-With") == "fetch"


def published_post(db, post_id):
    p = db.execute("SELECT * FROM posts WHERE id = ? AND status = 'published'", (post_id,)).fetchone()
    if p is None:
        abort(404)
    return p


@bp.route("/post", methods=["POST"])
@login_required
def create_post():
    db = get_db()
    try:
        body = clean_text(request.form.get("body"), "Post", 500, required=False)
        image = None
        f = request.files.get("image")
        if f and f.filename:
            image = save_image(f, "posts")
        if not body and not image:
            raise ValidationError("Write something or attach an image.")
        with db:
            db.execute("INSERT INTO posts (author_id, kind, body, image, status, published_at) VALUES (?, 'text', ?, ?, 'published', datetime('now'))",
                       (g.user["id"], body, image))
        flash("Posted.", "ok")
    except (ValidationError, UploadError) as e:
        flash(str(e), "error")
    return back()


@bp.route("/post/<int:post_id>/like", methods=["POST"])
@login_required
def like(post_id):
    db = get_db()
    published_post(db, post_id)
    with db:
        cur = db.execute("DELETE FROM likes WHERE user_id=? AND post_id=?", (g.user["id"], post_id))
        liked = cur.rowcount == 0
        if liked:
            db.execute("INSERT INTO likes (user_id, post_id) VALUES (?,?)", (g.user["id"], post_id))
    count = db.execute("SELECT COUNT(*) FROM likes WHERE post_id=?", (post_id,)).fetchone()[0]
    if wants_json():
        return jsonify(liked=liked, count=count)
    return back()


@bp.route("/post/<int:post_id>/comment", methods=["POST"])
@login_required
def comment(post_id):
    db = get_db()
    published_post(db, post_id)
    try:
        body = clean_text(request.form.get("body"), "Comment", 300)
        with db:
            db.execute("INSERT INTO comments (post_id, author_id, body) VALUES (?,?,?)", (post_id, g.user["id"], body))
    except ValidationError as e:
        flash(str(e), "error")
    return redirect(url_for("public.post_detail", post_id=post_id))


@bp.route("/comment/<int:comment_id>/delete", methods=["POST"])
@login_required
def delete_comment(comment_id):
    db = get_db()
    c = db.execute("SELECT * FROM comments WHERE id=?", (comment_id,)).fetchone()
    if c is None:
        abort(404)
    if g.user["role"] != "admin" and c["author_id"] != g.user["id"]:
        abort(403)
    with db:
        db.execute("DELETE FROM comments WHERE id=?", (comment_id,))
        if g.user["role"] == "admin":
            audit(db, g.user["id"], "delete", "comment", comment_id, "removed by admin")
    return redirect(url_for("public.post_detail", post_id=c["post_id"]))


@bp.route("/post/<int:post_id>/share", methods=["POST"])
@login_required
def share(post_id):
    db = get_db()
    p = published_post(db, post_id)
    if p["repost_of_id"]:
        abort(400, "You cannot share a share. Share the original post instead.")
    if p["author_id"] == g.user["id"]:
        flash("You cannot share your own post.", "error")
        return back()
    with db:
        cur = db.execute("DELETE FROM posts WHERE author_id=? AND repost_of_id=?", (g.user["id"], post_id))
        if cur.rowcount == 0:
            db.execute("INSERT INTO posts (author_id, kind, repost_of_id, status, published_at) VALUES (?, 'text', ?, 'published', datetime('now'))",
                       (g.user["id"], post_id))
            flash("Shared to your profile.", "ok")
        else:
            flash("Share removed.", "ok")
    return back()


@bp.route("/post/<int:post_id>/delete", methods=["POST"])
@login_required
def delete_post(post_id):
    db = get_db()
    p = db.execute("SELECT * FROM posts WHERE id = ?", (post_id,)).fetchone()
    if p is None:
        abort(404)
    if p["author_id"] != g.user["id"] and g.user["role"] != "admin":
        abort(403)
    if p["kind"] in ("match", "transfer", "news") and g.user["role"] != "admin":
        abort(403)
    with db:
        db.execute("DELETE FROM posts WHERE id = ?", (post_id,))
        if g.user["role"] == "admin" and p["author_id"] != g.user["id"]:
            audit(db, g.user["id"], "delete", "post", post_id, "removed by admin")
    flash("Post deleted.", "ok")
    return back()


@bp.route("/u/<username>/follow", methods=["POST"])
@login_required
def follow(username):
    db = get_db()
    u = db.execute("SELECT id FROM users WHERE username = ? AND is_active = 1 AND role != 'admin'", (username,)).fetchone()
    if u is None:
        abort(404)
    if u["id"] == g.user["id"]:
        flash("You cannot follow yourself.", "error")
        return back("public.profile", username=username)
    with db:
        cur = db.execute("DELETE FROM follows WHERE follower_id=? AND followee_id=?", (g.user["id"], u["id"]))
        if cur.rowcount == 0:
            db.execute("INSERT INTO follows (follower_id, followee_id) VALUES (?,?)", (g.user["id"], u["id"]))
    return back("public.profile", username=username)


@bp.route("/club/<slug>/follow", methods=["POST"])
@login_required
def follow_club(slug):
    db = get_db()
    c = db.execute("SELECT id FROM clubs WHERE slug = ?", (slug,)).fetchone()
    if c is None:
        abort(404)
    with db:
        cur = db.execute("DELETE FROM club_follows WHERE user_id=? AND club_id=?", (g.user["id"], c["id"]))
        if cur.rowcount == 0:
            db.execute("INSERT INTO club_follows (user_id, club_id) VALUES (?,?)", (g.user["id"], c["id"]))
    return back("public.club", slug=slug)


@bp.route("/settings", methods=["GET", "POST"])
@login_required
def settings():
    db = get_db()
    if request.method == "POST":
        try:
            bio = clean_text(request.form.get("bio"), "Bio", 160, required=False)
            club = request.form.get("favorite_club_id", "")
            club_id = int(club) if club.isdigit() else None
            if club_id and not db.execute("SELECT 1 FROM clubs WHERE id=?", (club_id,)).fetchone():
                raise ValidationError("Unknown club.")
            managed = request.form.get("managed_club_id", "")
            manager_id = int(managed) if managed.isascii() and managed.isdigit() and len(managed) < 10 else None
            if managed and (not manager_id or not db.execute("SELECT 1 FROM clubs WHERE id=?", (manager_id,)).fetchone()):
                raise ValidationError("Unknown managed club.")
            avatar = g.user["avatar"]
            f = request.files.get("avatar")
            if f and f.filename:
                avatar = save_image(f, "avatars")
            with db:
                db.execute("UPDATE users SET bio=?, favorite_club_id=?, avatar=?, managed_club_id=? WHERE id=?", (bio, club_id, avatar, manager_id, g.user["id"]))
            flash("Profile updated.", "ok")
            return redirect(url_for("public.profile", username=g.user["username"]))
        except (ValidationError, UploadError) as e:
            flash(str(e), "error")
    clubs = db.execute("SELECT * FROM clubs ORDER BY name").fetchall()
    return render_template("settings.html", clubs=clubs)
