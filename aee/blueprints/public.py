
from io import BytesIO

from flask import (
    Blueprint,
    abort,
    current_app,
    g,
    render_template,
    request,
    send_from_directory,
    send_file,
)

from ..db import get_db
from ..security import MEDIA_RE
from ..services import feed as feedsvc
from ..services.fixtures import FIXTURE_SELECT
from ..services.standings import active_season, league_table, main_league, overall_record
from ..services.transfers import TRANSFER_SELECT

bp = Blueprint("public", __name__)


def me():
    return g.user["id"] if g.user else 0


@bp.route("/")
def feed():
    db = get_db()
    tab = request.args.get("tab", "following" if g.user else "all")

    if tab not in ("all", "following", "official"):
        tab = "all"

    posts, nxt = feedsvc.timeline(
        db, me(), tab, request.args.get("before", type=int)
    )

    season = active_season(db)
    mini = []
    league = main_league(db)

    if season and league:
        mini = league_table(db, season["id"], league["id"])

    return render_template(
        "feed.html",
        posts=posts,
        next_before=nxt,
        tab=tab,
        mini=mini,
        season=season
    )


@bp.route("/post/<int:post_id>")
def post_detail(post_id):
    db = get_db()

    rows, _ = feedsvc.query_posts(
        db, me(), "AND p.id = :pid",
        {"pid": post_id}, limit=1
    )

    if not rows:
        abort(404)

    comments = db.execute(
        "SELECT c.*, u.username, u.role, u.avatar "
        "FROM comments c JOIN users u ON u.id = c.author_id "
        "WHERE c.post_id = ? ORDER BY c.id",
        (post_id,)
    ).fetchall()

    return render_template(
        "post_detail.html",
        post=rows[0],
        comments=comments
    )


@bp.route("/u/<username>")
def profile(username):
    db = get_db()

    u = db.execute(
        "SELECT u.*, c.name AS club_name, c.slug AS club_slug, "
        "(SELECT name FROM clubs WHERE id=u.managed_club_id) "
        "AS managed_club_name "
        "FROM users u LEFT JOIN clubs c "
        "ON c.id = u.favorite_club_id "
        "WHERE u.username = ? AND u.is_active = 1",
        (username,)
    ).fetchone()

    if u is None:
        abort(404)

    posts, nxt = feedsvc.query_posts(
        db, me(), "AND p.author_id = :aid",
        {"aid": u["id"]},
        request.args.get("before", type=int)
    )

    counts = db.execute(
        "SELECT "
        "(SELECT COUNT(*) FROM follows WHERE followee_id = :i) AS followers, "
        "(SELECT COUNT(*) FROM follows WHERE follower_id = :i) AS following",
        {"i": u["id"]}
    ).fetchone()

    following = bool(
        g.user and db.execute(
            "SELECT 1 FROM follows WHERE follower_id=? AND followee_id=?",
            (g.user["id"], u["id"])
        ).fetchone()
    )

    season = active_season(db)

    record = overall_record(
        db, u["managed_club_id"], season["id"]
    ) if season and u["managed_club_id"] else None

    moves = db.execute(
        TRANSFER_SELECT +
        " WHERE t.transfer_status='official' "
        "AND t.source!='simulated' "
        "AND (t.from_club_id=? OR t.to_club_id=?) "
        "ORDER BY t.transfer_date DESC LIMIT 10",
        (u["managed_club_id"], u["managed_club_id"])
    ).fetchall() if u["managed_club_id"] else []

    return render_template(
        "profile.html",
        u=u,
        posts=posts,
        next_before=nxt,
        counts=counts,
        following=following,
        record=record,
        manager_season=season,
        moves=moves
    )


@bp.route("/clubs")
def clubs():
    db = get_db()

    season = active_season(db)
    league = main_league(db)

    table = league_table(
        db, season["id"], league["id"]
    ) if season and league else []

    positions = {r["club"]["id"]: r for r in table}

    rows = db.execute(
        "SELECT * FROM clubs ORDER BY name"
    ).fetchall()

    return render_template(
        "clubs.html",
        clubs=rows,
        positions=positions,
        season=season
    )


@bp.route("/club/<slug>")
def club(slug):
    db = get_db()

    c = db.execute(
        "SELECT * FROM clubs WHERE slug = ?",
        (slug,)
    ).fetchone()

    if c is None:
        abort(404)

    season, league = active_season(db), main_league(db)

    row = overall = None
    upcoming = results = []

    if season:
        if league:
            row = next(
                (
                    r for r in league_table(
                        db, season["id"], league["id"]
                    )
                    if r["club"]["id"] == c["id"]
                ),
                None
            )

        overall = overall_record(
            db, c["id"], season["id"]
        )

        base = (
            FIXTURE_SELECT +
            " WHERE f.season_id = ? "
            "AND (f.home_club_id = ? OR f.away_club_id = ?) "
            "AND f.source != 'simulated' "
        )

        upcoming = db.execute(
            base +
            "AND f.status IN ('scheduled','postponed') "
            "ORDER BY f.match_date, f.id LIMIT 6",
            (season["id"], c["id"], c["id"])
        ).fetchall()

        results = db.execute(
            base +
            "AND f.status = 'played' "
            "ORDER BY f.match_date DESC, f.id DESC LIMIT 8",
            (season["id"], c["id"], c["id"])
        ).fetchall()

    transfers = db.execute(
        TRANSFER_SELECT +
        " WHERE (t.from_club_id = ? OR t.to_club_id = ?) "
        "AND t.source != 'simulated' "
        "ORDER BY t.transfer_date DESC, t.id DESC LIMIT 20",
        (c["id"], c["id"])
    ).fetchall()

    news = feedsvc.club_news(db, me(), c["id"])

    following = bool(
        g.user and db.execute(
            "SELECT 1 FROM club_follows WHERE user_id=? AND club_id=?",
            (g.user["id"], c["id"])
        ).fetchone()
    )

    return render_template(
        "club.html",
        club=c,
        season=season,
        row=row,
        overall=overall,
        upcoming=upcoming,
        results=results,
        transfers=transfers,
        news=news,
        following=following
    )


@bp.route("/fixtures")
def fixtures():
    db = get_db()

    seasons = db.execute(
        "SELECT * FROM seasons ORDER BY id DESC"
    ).fetchall()

    comps = db.execute(
        "SELECT * FROM competitions ORDER BY id"
    ).fetchall()

    default_season = active_season(db)
    default_league = main_league(db)

    sid = request.args.get("season", type=int) or (
        default_season["id"] if default_season else None
    )

    cid = request.args.get("competition", type=int) or (
        default_league["id"] if default_league else None
    )

    season = next(
        (s for s in seasons if s["id"] == sid), None
    )

    comp = next(
        (c for c in comps if c["id"] == cid), None
    )

    table, upcoming, results = [], [], []

    if season and comp:
        table = league_table(
            db, season["id"], comp["id"]
        )

        base = (
            FIXTURE_SELECT +
            " WHERE f.season_id = ? "
            "AND f.competition_id = ? "
            "AND f.source != 'simulated' "
        )

        upcoming = db.execute(
            base +
            "AND f.status IN ('scheduled','postponed','cancelled') "
            "ORDER BY f.match_date, f.id",
            (season["id"], comp["id"])
        ).fetchall()

        results = db.execute(
            base +
            "AND f.status = 'played' "
            "ORDER BY f.match_date DESC, f.id DESC",
            (season["id"], comp["id"])
        ).fetchall()

    return render_template(
        "fixtures.html",
        seasons=seasons,
        comps=comps,
        season=season,
        comp=comp,
        table=table,
        upcoming=upcoming,
        results=results
    )


@bp.route("/transfers")
def transfers():
    db = get_db()

    club_id = request.args.get("club", type=int)
    status = request.args.get("status", "")

    sql = TRANSFER_SELECT + " WHERE t.source != 'simulated'"
    args = []

    if club_id:
        sql += " AND (t.from_club_id = ? OR t.to_club_id = ?)"
        args.extend([club_id, club_id])

    if status in ("rumor", "talks", "agreed", "official", "failed"):
        sql += " AND t.transfer_status=?"
        args.append(status)

    rows = db.execute(
        sql +
        " ORDER BY t.transfer_date DESC, t.id DESC LIMIT 200",
        args
    ).fetchall()

    return render_template(
        "transfers.html",
        transfers=rows,
        clubs=db.execute(
            "SELECT * FROM clubs ORDER BY name"
        ).fetchall(),
        club_id=club_id,
        status=status
    )


@bp.route("/media/<path:name>")
def media(name):
    if not MEDIA_RE.fullmatch(name):
        abort(404)

    if current_app.config["DATABASE"].startswith(
        ("postgresql://", "postgres://")
    ):
        row = get_db().execute(
            "SELECT content FROM media_files WHERE name = ?",
            (name,)
        ).fetchone()

        if row is not None:
            return send_file(
                BytesIO(bytes(row["content"])),
                download_name=name.split("/")[-1],
                max_age=86400
            )

    return send_from_directory(
        current_app.config["UPLOAD_DIR"],
        name,
        max_age=86400
    )
