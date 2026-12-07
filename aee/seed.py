"""Loads the full Premier League season of the FM26 save (all 380 fixtures, played ones with scores).

Adds the 17 clubs that are not tracked by default, creates the season if needed, puts all 20
clubs into it and imports aee/data/fm26_2025_26_fixtures.csv through the normal fixture
importer, so every row goes through the same validation and duplicate detection as an admin
CSV upload. Rows are stored with the provenance `fm_export`. Safe to run twice.
"""
import pathlib

from .importers import import_fixtures
from .services.common import ValidationError, audit
from .services.fixtures import resolve_club

CSV_PATH = pathlib.Path(__file__).parent / "data" / "fm26_2025_26_fixtures.csv"
SEASON_NAME = "2025/26"

# name, short name, primary colour (editable later under Admin -> Teams)
OTHER_CLUBS = [
    ("Aston Villa", "AVL", "#670e36"), ("AFC Bournemouth", "BOU", "#da291c"), ("Brentford", "BRE", "#e30613"),
    ("Brighton & Hove Albion", "BHA", "#0057b8"), ("Chelsea", "CHE", "#034694"), ("Coventry City", "COV", "#5bc2e7"),
    ("Crystal Palace", "CRY", "#1b458f"), ("Everton", "EVE", "#003399"), ("Fulham", "FUL", "#4a4a4a"),
    ("Hull City", "HUL", "#f5a12d"), ("Ipswich Town", "IPS", "#3a64a3"), ("Leeds United", "LEE", "#c9a600"),
    ("Manchester City", "MCI", "#6cabdd"), ("Newcastle United", "NEW", "#3b3b3b"), ("Nottingham Forest", "NFO", "#dd0000"),
    ("Sunderland", "SUN", "#eb172b"), ("Tottenham Hotspur", "TOT", "#132257"),
]
TRACKED = ["Arsenal", "Liverpool", "Manchester United"]


def seed_premier_league(db, season_name=SEASON_NAME, csv_path=CSV_PATH, source="fm_export"):
    """Returns (clubs_added, fixtures_created, fixtures_skipped). All-or-nothing."""
    from .blueprints.admin import slugify  # same slug rules as Admin -> Teams

    admin = db.execute("SELECT id FROM users WHERE role = 'admin'").fetchone()
    actor = admin["id"] if admin else None
    added = 0
    with db:
        season = db.execute("SELECT id FROM seasons WHERE name = ? COLLATE NOCASE", (season_name,)).fetchone()
        if season is None:
            cur = db.execute("INSERT INTO seasons (name, is_active) VALUES (?, 0)", (season_name,))
            season = {"id": cur.lastrowid}
        sid = season["id"]
        for name, short, color in OTHER_CLUBS:
            if resolve_club(db, name) is None:
                db.execute("INSERT INTO clubs (slug, name, short_name, primary_color) VALUES (?,?,?,?)",
                           (slugify(name), name, short, color))
                added += 1
        for name in TRACKED + [c[0] for c in OTHER_CLUBS]:
            club = resolve_club(db, name)
            if club is None:
                raise ValidationError(f"Tracked club {name} is missing from the database.")
            db.execute("INSERT OR IGNORE INTO season_clubs (season_id, club_id) VALUES (?,?)", (sid, club["id"]))
        res = import_fixtures(db, "csv", pathlib.Path(csv_path).read_bytes(), sid, source, actor)
        if res.errors:
            raise ValidationError("; ".join(res.errors[:5]))  # rolls everything back
        # make it the active season unless the current active one already holds fixtures
        active = db.execute("SELECT id FROM seasons WHERE is_active = 1").fetchone()
        if active is None or (active["id"] != sid and not db.execute("SELECT 1 FROM fixtures WHERE season_id = ?", (active["id"],)).fetchone()):
            db.execute("UPDATE seasons SET is_active = 0")
            db.execute("UPDATE seasons SET is_active = 1 WHERE id = ?", (sid,))
        audit(db, actor, "import", "fixtures", sid, f"FM26 calendar: {added} clubs, {res.created} fixtures, {res.skipped} skipped")
    return added, res.created, res.skipped
