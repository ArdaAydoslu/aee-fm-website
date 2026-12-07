from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for
from ..db import get_db
from ..security import login_required, limiter
bp = Blueprint("messages", __name__, url_prefix="/messages")

@bp.route("/")
@login_required
def inbox():
    db = get_db()
    users = db.execute("SELECT id, username FROM users WHERE id != ? AND is_active=1 AND role != 'official' ORDER BY username", (g.user['id'],)).fetchall()
    return render_template("messages.html", users=users)

@bp.route("/<int:uid>", methods=["GET", "POST"])
@login_required
def thread(uid):
    db = get_db()
    me = g.user['id']
    other = db.execute("SELECT id, username FROM users WHERE id=? AND id != ? AND is_active=1 AND role != 'official'", (uid, me)).fetchone()
    if not other:
        abort(404)
    if request.method == 'POST':
        key = f'dm:{me}'
        if limiter.blocked(key, 30, 60):
            abort(429, 'Too many messages. Try again shortly.')
        body = request.form.get('body', '').strip()
        if not 1 <= len(body) <= 2000:
            flash('Message must contain 1–2000 characters.', 'error')
        else:
            with db:
                db.execute('INSERT INTO direct_messages(sender_id,recipient_id,body) VALUES (?,?,?)', (me,uid,body))
            limiter.hit(key,60)
        return redirect(url_for('messages.thread',uid=uid))
    rows = db.execute('SELECT * FROM direct_messages WHERE (sender_id=? AND recipient_id=?) OR (sender_id=? AND recipient_id=?) ORDER BY id DESC LIMIT 200', (me,uid,uid,me)).fetchall()
    return render_template('messages.html', other=other, messages=list(reversed(rows)))
