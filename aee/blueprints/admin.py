import re
import sqlite3

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from ..db import get_db
from ..importers import REGISTRY, ImportFormatError, import_fixtures
from ..security import UploadError, save_image, valid_media_path
from ..services import suggest
from ..services.common import SOURCES, ValidationError, audit, clean_text, parse_int
from ..services.feed import attach
from ..services.fixtures import FIXTURE_SELECT, STATUSES, get_fixture, insert_fixture, update_fixture, validate_fixture
from ..services.standings import active_season
from ..services.transfers import TRANSFER_SELECT, get_transfer, insert_transfer, update_transfer, validate_transfer

bp = Blueprint("admin", __name__, url_prefix="/admin")


@bp.before_request
def guard():
    # Runs for every /admin route, on the server: anonymous -> login, non-admin -> 403.
    if g.user is None:
        return redirect(url_for("auth.login", next=request.path))
    if g.user["role"] != "admin":
        abort(403)


def pick_season(db):
    sid = request.values.get("season", type=int)
    if sid:
        s = db.execute("SELECT * FROM seasons WHERE id=?", (sid,)).fetchone()
        if s:
            return s
    return active_season(db) or db.execute("SELECT * FROM seasons ORDER BY id DESC LIMIT 1").fetchone()


def season_clubs(db, season_id):
    return db.execute("SELECT c.* FROM season_clubs sc JOIN clubs c ON c.id=sc.club_id WHERE sc.season_id=? ORDER BY c.name", (season_id,)).fetchall()


def official(db):
    return db.execute("SELECT * FROM users WHERE role='official'").fetchone()


def slugify(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "club"


# ---------- overview ----------
@bp.route("/")
def dashboard():
    db = get_db()
    one = lambda q: db.execute(q).fetchone()[0]
    stats = dict(
        users=one("SELECT COUNT(*) FROM users WHERE role='user'"),
        fixtures=one("SELECT COUNT(*) FROM fixtures"), played=one("SELECT COUNT(*) FROM fixtures WHERE status='played'"),
        transfers=one("SELECT COUNT(*) FROM transfers"),
        published=one("SELECT COUNT(*) FROM posts WHERE kind != 'text' AND status='published'"),
        drafts=one("SELECT COUNT(*) FROM posts WHERE status='draft'"))
    no_post = db.execute(FIXTURE_SELECT + " WHERE f.status='played' AND f.source != 'simulated' AND NOT EXISTS "
                         "(SELECT 1 FROM posts p WHERE p.fixture_id=f.id AND p.kind='match') ORDER BY f.match_date DESC, f.id DESC LIMIT 8").fetchall()
    tr_no_post = db.execute(TRANSFER_SELECT + " WHERE t.source != 'simulated' AND NOT EXISTS "
                            "(SELECT 1 FROM posts p WHERE p.transfer_id=t.id AND p.kind='transfer') ORDER BY t.transfer_date DESC LIMIT 8").fetchall()
    activity = db.execute("SELECT a.*, u.username FROM activity_log a LEFT JOIN users u ON u.id=a.actor_id ORDER BY a.id DESC LIMIT 8").fetchall()
    return render_template("admin/dashboard.html", stats=stats, season=active_season(db), no_post=no_post, tr_no_post=tr_no_post, activity=activity)


# ---------- seasons ----------
@bp.route("/seasons", methods=["GET", "POST"])
def seasons():
    db = get_db()
    if request.method == "POST":
        try:
            name = clean_text(request.form.get("name"), "Season name", 20)
            ids = {parse_int(x, "Team") for x in request.form.getlist("clubs")}
            valid = {r["id"] for r in db.execute("SELECT id FROM clubs")}
            if len(ids) < 2 or not ids <= valid:
                raise ValidationError("Select at least two valid teams for the season.")
            with db:
                first = db.execute("SELECT COUNT(*) FROM seasons WHERE is_active=1").fetchone()[0] == 0
                cur = db.execute("INSERT INTO seasons (name, is_active) VALUES (?,?)", (name, 1 if first else 0))
                db.executemany("INSERT INTO season_clubs (season_id, club_id) VALUES (?,?)", [(cur.lastrowid, i) for i in ids])
                audit(db, g.user["id"], "create", "season", cur.lastrowid, name)
            flash(f"Season {name} created.", "ok")
            return redirect(url_for("admin.seasons"))
        except sqlite3.IntegrityError:
            flash("A season with this name already exists.", "error")
        except ValidationError as e:
            flash(str(e), "error")
    rows = db.execute("SELECT s.*, (SELECT COUNT(*) FROM fixtures f WHERE f.season_id=s.id) AS fixtures FROM seasons s ORDER BY s.id DESC").fetchall()
    teams = {s["id"]: season_clubs(db, s["id"]) for s in rows}
    return render_template("admin/seasons.html", seasons=rows, teams=teams, clubs=db.execute("SELECT * FROM clubs ORDER BY name").fetchall())


@bp.route("/seasons/<int:sid>/activate", methods=["POST"])
def season_activate(sid):
    db = get_db()
    if not db.execute("SELECT 1 FROM seasons WHERE id=?", (sid,)).fetchone():
        abort(404)
    with db:
        db.execute("UPDATE seasons SET is_active=0")
        db.execute("UPDATE seasons SET is_active=1 WHERE id=?", (sid,))
        audit(db, g.user["id"], "activate", "season", sid)
    flash("Season activated.", "ok")
    return redirect(url_for("admin.seasons"))


@bp.route("/seasons/<int:sid>/teams", methods=["POST"])
def season_teams(sid):
    db = get_db()
    if not db.execute("SELECT 1 FROM seasons WHERE id=?", (sid,)).fetchone():
        abort(404)
    try:
        ids = {parse_int(x, "Team") for x in request.form.getlist("clubs")}
        valid = {r["id"] for r in db.execute("SELECT id FROM clubs")}
        if len(ids) < 2 or not ids <= valid:
            raise ValidationError("Select at least two valid teams.")
        used = {r[0] for r in db.execute("SELECT home_club_id FROM fixtures WHERE season_id=? UNION SELECT away_club_id FROM fixtures WHERE season_id=?", (sid, sid))}
        if not used <= ids:
            raise ValidationError("A deselected team already has fixtures in this season. Delete those fixtures first.")
        with db:
            db.execute("DELETE FROM season_clubs WHERE season_id=?", (sid,))
            db.executemany("INSERT INTO season_clubs (season_id, club_id) VALUES (?,?)", [(sid, i) for i in ids])
            audit(db, g.user["id"], "update", "season_teams", sid)
        flash("Season teams updated.", "ok")
    except ValidationError as e:
        flash(str(e), "error")
    return redirect(url_for("admin.seasons"))


@bp.route("/seasons/<int:sid>/delete", methods=["POST"])
def season_delete(sid):
    db = get_db()
    if db.execute("SELECT 1 FROM fixtures WHERE season_id=?", (sid,)).fetchone():
        flash("This season has fixtures. Delete them first.", "error")
    else:
        with db:
            db.execute("UPDATE transfers SET season_id=NULL WHERE season_id=?", (sid,))
            db.execute("DELETE FROM seasons WHERE id=?", (sid,))
            audit(db, g.user["id"], "delete", "season", sid)
        flash("Season deleted.", "ok")
    return redirect(url_for("admin.seasons"))


# ---------- fixtures ----------
def fixture_form_data():
    f = request.form
    return dict(competition=f.get("competition_id"), home=f.get("home_id"), away=f.get("away_id"), match_date=f.get("match_date"),
                status=f.get("status", "scheduled"), home_score=f.get("home_score"), away_score=f.get("away_score"),
                round_label=f.get("round_label"), source=f.get("source", "manual_admin"))


@bp.route("/fixtures")
def fixtures():
    db = get_db()
    season = pick_season(db)
    rows, comp_id, status = [], request.args.get("competition", type=int), request.args.get("status", "")
    if season:
        sql, args = FIXTURE_SELECT + " WHERE f.season_id = ?", [season["id"]]
        if comp_id:
            sql += " AND f.competition_id = ?"
            args.append(comp_id)
        if status in STATUSES:
            sql += " AND f.status = ?"
            args.append(status)
        rows = db.execute(sql + " ORDER BY f.match_date, f.id", args).fetchall()
    return render_template("admin/fixtures.html", season=season, seasons=db.execute("SELECT * FROM seasons ORDER BY id DESC").fetchall(),
                           fixtures=rows, clubs=season_clubs(db, season["id"]) if season else [],
                           comps=db.execute("SELECT * FROM competitions ORDER BY id").fetchall(), comp_id=comp_id, status=status,
                           statuses=STATUSES, sources=SOURCES, importers=REGISTRY.values())


@bp.route("/fixtures/new", methods=["POST"])
def fixture_new():
    db = get_db()
    sid = request.form.get("season_id", type=int)
    try:
        clean = validate_fixture(db, sid, fixture_form_data())
        with db:
            fid = insert_fixture(db, clean, g.user["id"])
            audit(db, g.user["id"], "create", "fixture", fid, f"{clean['match_date']} {clean['status']}")
        flash("Fixture added.", "ok")
    except ValidationError as e:
        flash(str(e), "error")
    return redirect(url_for("admin.fixtures", season=sid))


@bp.route("/fixtures/<int:fid>/edit", methods=["GET", "POST"])
def fixture_edit(fid):
    db = get_db()
    fx = get_fixture(db, fid)
    if fx is None:
        abort(404)
    if request.method == "POST":
        try:
            clean = validate_fixture(db, fx["season_id"], fixture_form_data())
            with db:
                update_fixture(db, fid, clean)
                audit(db, g.user["id"], "update", "fixture", fid, f"{fx['status']}→{clean['status']} {clean['home_score']}-{clean['away_score']}")
            flash("Fixture updated.", "ok")
            return redirect(url_for("admin.fixtures", season=fx["season_id"]))
        except ValidationError as e:
            flash(str(e), "error")
    return render_template("admin/fixture_edit.html", f=fx, clubs=season_clubs(db, fx["season_id"]),
                           comps=db.execute("SELECT * FROM competitions ORDER BY id").fetchall(), statuses=STATUSES, sources=SOURCES)


@bp.route("/fixtures/<int:fid>/delete", methods=["POST"])
def fixture_delete(fid):
    db = get_db()
    fx = get_fixture(db, fid)
    if fx is None:
        abort(404)
    if db.execute("SELECT 1 FROM posts WHERE fixture_id=?", (fid,)).fetchone():
        flash("An AEESports post uses this match. Delete that post first.", "error")
    else:
        with db:
            db.execute("DELETE FROM fixtures WHERE id=?", (fid,))
            audit(db, g.user["id"], "delete", "fixture", fid, f"{fx['home_name']} v {fx['away_name']} {fx['match_date']}")
        flash("Fixture deleted.", "ok")
    return redirect(url_for("admin.fixtures", season=fx["season_id"]))


@bp.route("/fixtures/import", methods=["POST"])
def fixture_import():
    db = get_db()
    sid = request.form.get("season_id", type=int)
    f = request.files.get("file")
    try:
        if not f or not f.filename:
            raise ValidationError("Choose a file to import.")
        source = request.form.get("source", "manual_admin")
        if source not in SOURCES:
            raise ValidationError("Invalid data source.")
        with db:
            res = import_fixtures(db, request.form.get("format", "csv"), f.read(1_000_001), sid, source, g.user["id"])
            if res.errors:
                db.rollback()
            else:
                audit(db, g.user["id"], "import", "fixtures", sid, f"created {res.created}, skipped {res.skipped}")
        if res.errors:
            flash(f"Nothing was imported. {len(res.errors)} problem(s): " + " | ".join(res.errors[:10]), "error")
        else:
            flash(f"Imported {res.created} fixture(s); {res.skipped} duplicate(s) skipped.", "ok")
    except (ValidationError, ImportFormatError) as e:
        flash(str(e), "error")
    return redirect(url_for("admin.fixtures", season=sid))


# ---------- results ----------
@bp.route("/results")
def results():
    db = get_db()
    season = pick_season(db)
    pending = recent = []
    if season:
        pending = db.execute(FIXTURE_SELECT + " WHERE f.season_id=? AND f.status IN ('scheduled','postponed') ORDER BY f.match_date, f.id", (season["id"],)).fetchall()
        recent = db.execute(FIXTURE_SELECT + " WHERE f.season_id=? AND f.status='played' ORDER BY f.match_date DESC, f.id DESC LIMIT 15", (season["id"],)).fetchall()
    return render_template("admin/results.html", season=season, seasons=db.execute("SELECT * FROM seasons ORDER BY id DESC").fetchall(),
                           pending=pending, recent=recent, statuses=STATUSES, saved=request.args.get("saved", type=int))


@bp.route("/fixtures/<int:fid>/result", methods=["POST"])
def fixture_result(fid):
    db = get_db()
    fx = get_fixture(db, fid)
    if fx is None:
        abort(404)
    data = dict(competition=fx["competition_id"], home=fx["home_club_id"], away=fx["away_club_id"], match_date=request.form.get("match_date"),
                status=request.form.get("status", "played"), home_score=request.form.get("home_score"), away_score=request.form.get("away_score"),
                round_label=fx["round_label"], source=request.form.get("source", fx["source"]))
    saved = None
    try:
        clean = validate_fixture(db, fx["season_id"], data)
        with db:
            update_fixture(db, fid, clean)
            audit(db, g.user["id"], "result", "fixture", fid, f"{fx['home_name']} {clean['home_score']}-{clean['away_score']} {fx['away_name']} ({clean['status']})")
        flash("Result saved. Standings and club statistics are updated.", "ok")
        saved = fid if clean["status"] == "played" and clean["source"] != "simulated" else None
    except ValidationError as e:
        flash(str(e), "error")
    return redirect(url_for("admin.results", season=fx["season_id"], saved=saved))


# ---------- teams & competitions ----------
@bp.route("/teams", methods=["GET", "POST"])
def teams():
    db = get_db()
    if request.method == "POST":
        try:
            name = clean_text(request.form.get("name"), "Team name", 60)
            short = clean_text(request.form.get("short_name"), "Short name", 4).upper()
            color = request.form.get("primary_color", "#1fd36b")
            if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
                raise ValidationError("Colour must look like #1fd36b.")
            slug, n = slugify(name), 1
            while db.execute("SELECT 1 FROM clubs WHERE slug=?", (slug,)).fetchone():
                n += 1
                slug = f"{slugify(name)}-{n}"
            with db:
                cur = db.execute("INSERT INTO clubs (slug, name, short_name, primary_color) VALUES (?,?,?,?)", (slug, name, short, color))
                audit(db, g.user["id"], "create", "club", cur.lastrowid, name)
            flash("Team added.", "ok")
        except sqlite3.IntegrityError:
            flash("A team with this name already exists.", "error")
        except ValidationError as e:
            flash(str(e), "error")
        return redirect(url_for("admin.teams"))
    return render_template("admin/teams.html", clubs=db.execute("SELECT * FROM clubs ORDER BY name").fetchall(),
                           comps=db.execute("SELECT * FROM competitions ORDER BY id").fetchall())


@bp.route("/teams/<int:cid>", methods=["POST"])
def team_update(cid):
    db = get_db()
    c = db.execute("SELECT * FROM clubs WHERE id=?", (cid,)).fetchone()
    if c is None:
        abort(404)
    try:
        short = clean_text(request.form.get("short_name"), "Short name", 4).upper()
        color = request.form.get("primary_color", c["primary_color"])
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
            raise ValidationError("Colour must look like #1fd36b.")
        crest = c["crest"]
        f = request.files.get("crest")
        if f and f.filename:
            crest = save_image(f, "crests")
        with db:
            db.execute("UPDATE clubs SET short_name=?, primary_color=?, crest=? WHERE id=?", (short, color, crest, cid))
            audit(db, g.user["id"], "update", "club", cid, c["name"])
        flash("Team updated.", "ok")
    except (ValidationError, UploadError) as e:
        flash(str(e), "error")
    return redirect(url_for("admin.teams"))


@bp.route("/competitions", methods=["POST"])
def competition_new():
    db = get_db()
    try:
        name = clean_text(request.form.get("name"), "Competition name", 60)
        kind = request.form.get("kind")
        if kind not in ("league", "cup"):
            raise ValidationError("Competition type must be league or cup.")
        with db:
            cur = db.execute("INSERT INTO competitions (name, kind) VALUES (?,?)", (name, kind))
            audit(db, g.user["id"], "create", "competition", cur.lastrowid, name)
        flash("Competition added.", "ok")
    except sqlite3.IntegrityError:
        flash("A competition with this name already exists.", "error")
    except ValidationError as e:
        flash(str(e), "error")
    return redirect(url_for("admin.teams"))


# ---------- transfers ----------
def transfer_form_data():
    f = request.form
    return dict(player_name=f.get("player_name"), from_club_name=f.get("from_club_name"), to_club_name=f.get("to_club_name"),
                fee=f.get("fee"), kind=f.get("kind"), transfer_date=f.get("transfer_date"), source=f.get("source", "manual_admin"),
                season_id=f.get("season_id"), transfer_status=f.get("transfer_status"))


@bp.route("/transfers", methods=["GET", "POST"])
def transfers():
    db = get_db()
    if request.method == "POST":
        try:
            clean = validate_transfer(db, transfer_form_data())
            image = None
            f = request.files.get("image")
            if f and f.filename:
                image = save_image(f, "transfers")
            with db:
                tid = insert_transfer(db, clean, image, g.user["id"])
                audit(db, g.user["id"], "create", "transfer", tid, f"{clean['player_name']} → {clean['to_club_name']}")
            flash("Transfer saved. It is now available in the AEESports publisher.", "ok")
        except (ValidationError, UploadError) as e:
            flash(str(e), "error")
        return redirect(url_for("admin.transfers"))
    return render_template("admin/transfers.html", transfers=db.execute(TRANSFER_SELECT + " ORDER BY t.transfer_date DESC, t.id DESC").fetchall(),
                           clubs=db.execute("SELECT * FROM clubs ORDER BY name").fetchall(), seasons=db.execute("SELECT * FROM seasons ORDER BY id DESC").fetchall(),
                           active=active_season(db), sources=SOURCES)


@bp.route("/transfers/<int:tid>/edit", methods=["GET", "POST"])
def transfer_edit(tid):
    db = get_db()
    t = get_transfer(db, tid)
    if t is None:
        abort(404)
    if request.method == "POST":
        try:
            clean = validate_transfer(db, transfer_form_data())
            image = t["image"]
            f = request.files.get("image")
            if f and f.filename:
                image = save_image(f, "transfers")
            with db:
                update_transfer(db, tid, clean, image)
                audit(db, g.user["id"], "update", "transfer", tid, clean["player_name"])
            flash("Transfer updated.", "ok")
            return redirect(url_for("admin.transfers"))
        except (ValidationError, UploadError) as e:
            flash(str(e), "error")
    return render_template("admin/transfer_edit.html", t=t, clubs=db.execute("SELECT * FROM clubs ORDER BY name").fetchall(),
                           seasons=db.execute("SELECT * FROM seasons ORDER BY id DESC").fetchall(), sources=SOURCES)


@bp.route("/transfers/<int:tid>/delete", methods=["POST"])
def transfer_delete(tid):
    db = get_db()
    t = get_transfer(db, tid)
    if t is None:
        abort(404)
    if db.execute("SELECT 1 FROM posts WHERE transfer_id=?", (tid,)).fetchone():
        flash("An AEESports post uses this transfer. Delete that post first.", "error")
    else:
        with db:
            db.execute("DELETE FROM transfers WHERE id=?", (tid,))
            audit(db, g.user["id"], "delete", "transfer", tid, t["player_name"])
        flash("Transfer deleted.", "ok")
    return redirect(url_for("admin.transfers"))


# ---------- AEESports publishing ----------
def publisher_lists(db):
    fixtures = db.execute(FIXTURE_SELECT + " WHERE f.status='played' AND f.source != 'simulated' ORDER BY f.match_date DESC, f.id DESC LIMIT 300").fetchall()
    transfers = db.execute(TRANSFER_SELECT + " WHERE t.source != 'simulated' ORDER BY t.transfer_date DESC, t.id DESC LIMIT 300").fetchall()
    tracked = {r["name"] for r in db.execute("SELECT name FROM clubs")}
    fx_text = {f["id"]: suggest.fixture_text(f) for f in fixtures}
    tr_text = {t["id"]: suggest.turkish_transfer(t) for t in transfers}
    return fixtures, transfers, fx_text, tr_text


def parse_compose(db, existing):
    f = request.form
    kind = f.get("kind", "news")
    if kind not in ("news", "match", "transfer"):
        raise ValidationError("Choose a post type.")
    body = clean_text(f.get("body"), "Post text", 1000)
    fixture_id = transfer_id = None
    if kind == "match":
        fixture_id = f.get("fixture_id", type=int)
        fx = get_fixture(db, fixture_id) if fixture_id else None
        if fx is None or fx["status"] != "played":
            raise ValidationError("Select a played match from the database.")
        if fx["source"] == "simulated":
            raise ValidationError("Simulated matches cannot be published by AEESports.")
    if kind == "transfer":
        transfer_id = f.get("transfer_id", type=int)
        tr = get_transfer(db, transfer_id) if transfer_id else None
        if tr is None:
            raise ValidationError("Select a transfer from the database.")
        if tr["source"] == "simulated":
            raise ValidationError("Simulated transfers cannot be published by AEESports.")
    club_id = f.get("club_id", type=int)
    if club_id and not db.execute("SELECT 1 FROM clubs WHERE id=?", (club_id,)).fetchone():
        raise ValidationError("Unknown club.")
    image = f.get("image_path") or None
    if image and not valid_media_path(image):
        image = None
    if f.get("remove_image"):
        image = None
    up = request.files.get("image")
    if up and up.filename:
        image = save_image(up, "posts")
    return dict(kind=kind, body=body, fixture_id=fixture_id, transfer_id=transfer_id, club_id=club_id or None, image=image)


@bp.route("/publish", methods=["GET", "POST"])
def publish():
    db = get_db()
    off = official(db)
    post_id = request.values.get("post", type=int)
    existing = None
    if post_id:
        existing = db.execute("SELECT * FROM posts WHERE id=? AND author_id=?", (post_id, off["id"])).fetchone()
        if existing is None:
            abort(404)
    form = dict(kind="news", body="", fixture_id=request.args.get("fixture", type=int), transfer_id=request.args.get("transfer", type=int),
                club_id=None, image=None)
    if form["fixture_id"]:
        form["kind"] = "match"
    elif form["transfer_id"]:
        form["kind"] = "transfer"
    if existing:
        form.update(kind=existing["kind"], body=existing["body"], fixture_id=existing["fixture_id"], transfer_id=existing["transfer_id"],
                    club_id=existing["club_id"], image=existing["image"])
    preview = None
    if request.method == "POST":
        action = request.form.get("action", "preview")
        try:
            data = parse_compose(db, existing)
            form.update(data)
            if action == "publish" and not request.form.get("confirm_verified"):
                raise ValidationError("Tick the confirmation: you have checked that this information is accurate and confirmed.")
            if action in ("draft", "publish"):
                status = "published" if action == "publish" else "draft"
                try:
                    with db:
                        if existing:
                            db.execute("UPDATE posts SET kind=:kind, body=:body, image=:image, fixture_id=:fixture_id, transfer_id=:transfer_id, club_id=:club_id,"
                                       " status=:status, edited_at=datetime('now'), published_at=CASE WHEN :status='published' THEN COALESCE(published_at, datetime('now')) ELSE published_at END"
                                       " WHERE id=:id", {**data, "status": status, "id": existing["id"]})
                            pid = existing["id"]
                        else:
                            cur = db.execute("INSERT INTO posts (author_id, created_by, kind, body, image, fixture_id, transfer_id, club_id, status, published_at)"
                                             " VALUES (:a,:by,:kind,:body,:image,:fixture_id,:transfer_id,:club_id,:status, CASE WHEN :status='published' THEN datetime('now') END)",
                                             {**data, "a": off["id"], "by": g.user["id"], "status": status})
                            pid = cur.lastrowid
                        audit(db, g.user["id"], status, "aeesports_post", pid, data["kind"])
                except sqlite3.IntegrityError:
                    col, val = ("fixture_id", data["fixture_id"]) if data["kind"] == "match" else ("transfer_id", data["transfer_id"])
                    dup = db.execute(f"SELECT id FROM posts WHERE {col}=? AND kind=?", (val, data["kind"])).fetchone()
                    raise ValidationError(f"AEESports already has a post for this {data['kind']} (post #{dup['id'] if dup else '?'}). Edit it from News management.")
                flash("Published on AEESports." if status == "published" else "Saved as draft.", "ok")
                return redirect(url_for("admin.news"))
            preview = attach(db, {"id": 0, "author_id": off["id"], "username": off["username"], "role": "official", "avatar": None, "created_by": None,
                                  "kind": data["kind"], "body": data["body"], "image": data["image"], "fixture_id": data["fixture_id"],
                                  "transfer_id": data["transfer_id"], "club_id": data["club_id"], "repost_of_id": None, "status": "draft",
                                  "created_at": "", "published_at": None, "edited_at": None, "likes": 0, "comments": 0, "reposts": 0,
                                  "liked": 0, "reposted": 0})
        except (ValidationError, UploadError) as e:
            flash(str(e), "error")
            form.update(kind=request.form.get("kind", "news"), body=request.form.get("body", ""),
                        fixture_id=request.form.get("fixture_id", type=int), transfer_id=request.form.get("transfer_id", type=int),
                        club_id=request.form.get("club_id", type=int))
    fixtures, transfers, fx_text, tr_text = publisher_lists(db)
    return render_template("admin/publish.html", form=form, existing=existing, preview=preview, fixtures=fixtures, transfers=transfers,
                           fx_text=fx_text, tr_text=tr_text, clubs=db.execute("SELECT * FROM clubs ORDER BY name").fetchall())


@bp.route("/news")
def news():
    db = get_db()
    off = official(db)
    rows = db.execute("SELECT * FROM posts WHERE author_id=? ORDER BY id DESC LIMIT 200", (off["id"],)).fetchall()
    posts = [attach(db, dict(r, username=off["username"], role="official", avatar=None, likes=0, comments=0, reposts=0, liked=0, reposted=0)) for r in rows]
    return render_template("admin/news.html", posts=posts)


@bp.route("/news/<int:pid>/<action>", methods=["POST"])
def news_action(pid, action):
    db = get_db()
    off = official(db)
    p = db.execute("SELECT * FROM posts WHERE id=? AND author_id=?", (pid, off["id"])).fetchone()
    if p is None or action not in ("publish", "unpublish", "delete"):
        abort(404)
    with db:
        if action == "delete":
            db.execute("DELETE FROM posts WHERE id=?", (pid,))
        elif action == "publish":
            db.execute("UPDATE posts SET status='published', published_at=COALESCE(published_at, datetime('now')) WHERE id=?", (pid,))
        else:
            db.execute("UPDATE posts SET status='draft' WHERE id=?", (pid,))
        audit(db, g.user["id"], action, "aeesports_post", pid)
    flash(f"Post {action}ed." if action != "delete" else "Post deleted.", "ok")
    return redirect(url_for("admin.news"))


# ---------- users & activity ----------
@bp.route("/users")
def users():
    rows = get_db().execute("SELECT u.*, (SELECT COUNT(*) FROM posts p WHERE p.author_id=u.id) AS posts FROM users u ORDER BY u.id DESC").fetchall()
    return render_template("admin/users.html", users=rows)


@bp.route("/users/<int:uid>/toggle", methods=["POST"])
def user_toggle(uid):
    db = get_db()
    u = db.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    if u is None:
        abort(404)
    if u["role"] != "user":
        flash("The administrator and AEESports accounts cannot be suspended.", "error")
    else:
        with db:
            db.execute("UPDATE users SET is_active = 1 - is_active WHERE id=?", (uid,))
            audit(db, g.user["id"], "suspend" if u["is_active"] else "reinstate", "user", uid, u["username"])
        flash("User updated.", "ok")
    return redirect(url_for("admin.users"))


@bp.route("/activity")
def activity():
    rows = get_db().execute("SELECT a.*, u.username FROM activity_log a LEFT JOIN users u ON u.id=a.actor_id ORDER BY a.id DESC LIMIT 300").fetchall()
    return render_template("admin/activity.html", rows=rows)


@bp.route('/fm-updates', methods=['GET','POST'])
def fm_updates():
    db = get_db()
    seasons = db.execute('SELECT * FROM seasons ORDER BY is_active DESC,id DESC').fetchall()
    if request.method == 'POST':
        try:
            sid = request.form.get('season_id', type=int)
            f = request.files.get('file')
            if not f or not f.filename:
                raise ValidationError('Choose a CSV file.')
            rows = REGISTRY['csv'].parse(f.read(1_000_001))
            clean_rows, seen = [], set()
            for line, data in rows:
                try:
                    c = validate_fixture(db, sid, {**data, 'source':'fm_export'})
                    key = (sid,c['competition_id'],c['home_club_id'],c['away_club_id'],c['match_date'])
                    if key in seen:
                        raise ValidationError('Duplicate fixture in file.')
                    seen.add(key)
                    clean_rows.append((key,c))
                except ValidationError as e:
                    raise ValidationError(f'Row {line}: {e}')
            created = updated = skipped = 0
            with db:
                for key,c in clean_rows:
                    old = db.execute('SELECT * FROM fixtures WHERE season_id=? AND competition_id=? AND home_club_id=? AND away_club_id=? AND match_date=?',key).fetchone()
                    if not old:
                        insert_fixture(db,c,g.user['id']); created += 1
                    elif old['status']=='played' and c['status']!='played':
                        skipped += 1
                    elif all(old[k]==c[k] for k in ('status','home_score','away_score','round_label','source')):
                        skipped += 1
                    else:
                        update_fixture(db,old['id'],c); updated += 1
                audit(db,g.user['id'],'import','fixtures',sid,f'FM update: {created} new, {updated} updated, {skipped} skipped')
            flash(f'{created} new, {updated} updated, {skipped} unchanged/protected.', 'ok')
        except (ValidationError, ImportFormatError, sqlite3.IntegrityError) as e:
            flash(f'Nothing imported: {e}', 'error')
        return redirect(url_for('admin.fm_updates'))
    return render_template('admin/fm_updates.html', seasons=seasons)
