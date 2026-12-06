"""League tables are derived from stored results on every read, so they can never drift
from the fixtures. Simulated data is never counted."""

LEAGUE_CLAUSE = "f.status = 'played' AND f.source != 'simulated'"


def league_table(db, season_id, competition_id):
    comp = db.execute("SELECT * FROM competitions WHERE id = ?", (competition_id,)).fetchone()
    if comp is None or comp["kind"] != "league":
        return []
    rows = {}
    for c in db.execute("SELECT c.* FROM season_clubs sc JOIN clubs c ON c.id = sc.club_id WHERE sc.season_id = ?", (season_id,)):
        rows[c["id"]] = dict(club=dict(c), played=0, won=0, drawn=0, lost=0, gf=0, ga=0, gd=0, points=0, form=[])
    fixtures = db.execute(
        f"SELECT * FROM fixtures f WHERE f.season_id = ? AND f.competition_id = ? AND {LEAGUE_CLAUSE} "
        "ORDER BY match_date, id", (season_id, competition_id)).fetchall()
    for f in fixtures:
        for cid, gf, ga in ((f["home_club_id"], f["home_score"], f["away_score"]),
                            (f["away_club_id"], f["away_score"], f["home_score"])):
            r = rows.get(cid)
            if r is None:
                continue
            r["played"] += 1
            r["gf"] += gf
            r["ga"] += ga
            if gf > ga:
                r["won"] += 1
                r["points"] += comp["points_win"]
                r["form"].append("W")
            elif gf == ga:
                r["drawn"] += 1
                r["points"] += comp["points_draw"]
                r["form"].append("D")
            else:
                r["lost"] += 1
                r["form"].append("L")
    table = list(rows.values())
    for r in table:
        r["gd"] = r["gf"] - r["ga"]
        r["form"] = r["form"][-5:]
    # Premier League order: points, goal difference, goals scored, then name for a stable order.
    table.sort(key=lambda r: (-r["points"], -r["gd"], -r["gf"], r["club"]["name"].lower()))
    for i, r in enumerate(table, 1):
        r["position"] = i
    return table


def overall_record(db, club_id, season_id):
    """All-competition totals for one club in a season (verified data only)."""
    out = dict(played=0, won=0, drawn=0, lost=0, gf=0, ga=0)
    for f in db.execute(
            f"SELECT * FROM fixtures f WHERE f.season_id = ? AND (f.home_club_id = ? OR f.away_club_id = ?) AND {LEAGUE_CLAUSE}",
            (season_id, club_id, club_id)):
        gf, ga = (f["home_score"], f["away_score"]) if f["home_club_id"] == club_id else (f["away_score"], f["home_score"])
        out["played"] += 1
        out["gf"] += gf
        out["ga"] += ga
        out["won" if gf > ga else "drawn" if gf == ga else "lost"] += 1
    out["gd"] = out["gf"] - out["ga"]
    return out


def active_season(db):
    return db.execute("SELECT * FROM seasons WHERE is_active = 1").fetchone()


def main_league(db):
    return db.execute("SELECT * FROM competitions WHERE kind = 'league' ORDER BY id LIMIT 1").fetchone()
