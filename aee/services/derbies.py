"""Head-to-head matches between the three tracked clubs (shown in the right-hand column)."""
from .fixtures import FIXTURE_SELECT

BIG_THREE = ("arsenal", "liverpool", "manchester-united")
_IN = ",".join("?" * len(BIG_THREE))
_BASE = FIXTURE_SELECT + f" WHERE h.slug IN ({_IN}) AND a.slug IN ({_IN}) AND f.source != 'simulated' "


def derbies(db, played_limit=5, upcoming_limit=2):
    """Latest played matches between Arsenal, Liverpool and Manchester United (any season or
    competition), plus the next unplayed ones of the active season. Simulated rows never show."""
    args = BIG_THREE * 2
    results = db.execute(_BASE + "AND f.status = 'played' ORDER BY f.match_date DESC, f.id DESC LIMIT ?",
                         (*args, played_limit)).fetchall()
    upcoming = db.execute(
        _BASE + "AND f.status = 'scheduled' AND f.season_id = (SELECT id FROM seasons WHERE is_active = 1) "
                "ORDER BY f.match_date, f.id LIMIT ?", (*args, upcoming_limit)).fetchall()
    return dict(results=results, upcoming=upcoming)
