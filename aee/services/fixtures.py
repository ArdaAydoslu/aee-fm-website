"""Single validation path for fixtures, used by the admin form and every importer."""
import sqlite3

from .common import ValidationError, SOURCES, parse_date, parse_score, clean_text

STATUSES = ("scheduled", "played", "postponed", "cancelled")


def resolve_club(db, token):
    token = str(token or "").strip()
    if not token:
        return None
    if token.isdigit():
        r = db.execute("SELECT * FROM clubs WHERE id = ?", (int(token),)).fetchone()
        if r:
            return r
    return db.execute("SELECT * FROM clubs WHERE name = ? COLLATE NOCASE OR short_name = ? COLLATE NOCASE OR slug = ? COLLATE NOCASE",
                      (token, token, token)).fetchone()


def resolve_competition(db, token):
    token = str(token or "").strip()
    if token.isdigit():
        r = db.execute("SELECT * FROM competitions WHERE id = ?", (int(token),)).fetchone()
        if r:
            return r
    return db.execute("SELECT * FROM competitions WHERE name = ? COLLATE NOCASE", (token,)).fetchone()


def validate_fixture(db, season_id, data):
    """data: competition, home, away, match_date, status, home_score, away_score, round_label, source."""
    season = db.execute("SELECT id FROM seasons WHERE id = ?", (season_id,)).fetchone()
    if season is None:
        raise ValidationError("Season not found.")
    comp = resolve_competition(db, data.get("competition"))
    if comp is None:
        raise ValidationError("Unknown competition.")
    home, away = resolve_club(db, data.get("home")), resolve_club(db, data.get("away"))
    if home is None or away is None:
        raise ValidationError("Select a valid home and away team.")
    if home["id"] == away["id"]:
        raise ValidationError("Home and away team must be different.")
    in_season = {r["club_id"] for r in db.execute("SELECT club_id FROM season_clubs WHERE season_id = ?", (season_id,))}
    for c in (home, away):
        if c["id"] not in in_season:
            raise ValidationError(f"{c['name']} is not one of this season's active teams.")
    match_date = parse_date(data.get("match_date"), "Match date")
    status = (data.get("status") or "scheduled").strip().lower()
    if status not in STATUSES:
        raise ValidationError("Invalid match status.")
    source = (data.get("source") or "manual_admin").strip()
    if source not in SOURCES:
        raise ValidationError("Invalid data source.")
    hs, as_ = (data.get("home_score") or "").strip(), (data.get("away_score") or "").strip()
    if status == "played":
        home_score, away_score = parse_score(hs, "Home score"), parse_score(as_, "Away score")
    else:
        if hs or as_:
            raise ValidationError("Only played matches can have a score. Set the status to 'played' or clear the score.")
        home_score = away_score = None
    return dict(season_id=season_id, competition_id=comp["id"], home_club_id=home["id"], away_club_id=away["id"],
                match_date=match_date, status=status, home_score=home_score, away_score=away_score,
                round_label=clean_text(data.get("round_label"), "Round", 40, required=False), source=source)


def insert_fixture(db, clean, actor_id):
    try:
        cur = db.execute(
            "INSERT INTO fixtures (season_id, competition_id, home_club_id, away_club_id, match_date, round_label, status,"
            " home_score, away_score, source, created_by) VALUES (:season_id,:competition_id,:home_club_id,:away_club_id,"
            ":match_date,:round_label,:status,:home_score,:away_score,:source,:actor)", {**clean, "actor": actor_id})
    except sqlite3.IntegrityError:
        raise ValidationError("This fixture already exists (same teams, competition and date).")
    return cur.lastrowid


def update_fixture(db, fixture_id, clean):
    try:
        db.execute(
            "UPDATE fixtures SET competition_id=:competition_id, home_club_id=:home_club_id, away_club_id=:away_club_id,"
            " match_date=:match_date, round_label=:round_label, status=:status, home_score=:home_score,"
            " away_score=:away_score, source=:source, updated_at=datetime('now') WHERE id=:id", {**clean, "id": fixture_id})
    except sqlite3.IntegrityError:
        raise ValidationError("Another fixture with the same teams, competition and date already exists.")


FIXTURE_SELECT = """
SELECT f.*, comp.name AS competition, comp.kind AS competition_kind, s.name AS season,
       h.name AS home_name, h.short_name AS home_short, h.primary_color AS home_color, h.crest AS home_crest, h.slug AS home_slug,
       a.name AS away_name, a.short_name AS away_short, a.primary_color AS away_color, a.crest AS away_crest, a.slug AS away_slug
FROM fixtures f
JOIN competitions comp ON comp.id = f.competition_id
JOIN seasons s ON s.id = f.season_id
JOIN clubs h ON h.id = f.home_club_id
JOIN clubs a ON a.id = f.away_club_id
"""


def get_fixture(db, fixture_id):
    return db.execute(FIXTURE_SELECT + " WHERE f.id = ?", (fixture_id,)).fetchone()
