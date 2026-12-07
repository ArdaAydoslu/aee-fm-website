import sqlite3

from .common import ValidationError, SOURCES, clean_text, parse_date, parse_fee

TRANSFER_SELECT = """
SELECT t.*, fc.slug AS from_slug, fc.primary_color AS from_color, fc.crest AS from_crest, fc.short_name AS from_short,
       tc.slug AS to_slug, tc.primary_color AS to_color, tc.crest AS to_crest, tc.short_name AS to_short
FROM transfers t
LEFT JOIN clubs fc ON fc.id = t.from_club_id
LEFT JOIN clubs tc ON tc.id = t.to_club_id
"""


def get_transfer(db, tid):
    return db.execute(TRANSFER_SELECT + " WHERE t.id = ?", (tid,)).fetchone()


def _club(db, name):
    return db.execute("SELECT * FROM clubs WHERE name = ? COLLATE NOCASE", (name,)).fetchone()


def validate_transfer(db, data):
    player = clean_text(data.get("player_name"), "Player name", 80)
    from_name = clean_text(data.get("from_club_name"), "Previous club", 80)
    to_name = clean_text(data.get("to_club_name"), "New club", 80)
    fc, tc = _club(db, from_name), _club(db, to_name)
    if fc:
        from_name = fc["name"]
    if tc:
        to_name = tc["name"]
    if from_name.lower() == to_name.lower():
        raise ValidationError("Previous and new club must be different.")
    if not fc and not tc:
        raise ValidationError("At least one of the clubs must be a tracked club (Arsenal, Manchester United, Liverpool or one you added).")
    kind = (data.get("kind") or "permanent")
    if kind not in ("permanent", "loan"):
        raise ValidationError("Transfer type must be permanent or loan.")
    source = data.get("source") or "manual_admin"
    if source not in SOURCES:
        raise ValidationError("Invalid data source.")
    season_id = data.get("season_id")
    season_id = int(season_id) if str(season_id or "").isdigit() else None
    if season_id and not db.execute("SELECT 1 FROM seasons WHERE id = ?", (season_id,)).fetchone():
        raise ValidationError("Season not found.")
    status = data.get("transfer_status") or "official"
    if status not in ("rumor", "talks", "agreed", "official", "failed"):
        raise ValidationError("Invalid transfer status.")
    return dict(transfer_status=status, player_name=player, from_club_name=from_name, to_club_name=to_name,
                from_club_id=fc["id"] if fc else None, to_club_id=tc["id"] if tc else None,
                fee_amount=parse_fee(data.get("fee")), kind=kind,
                transfer_date=parse_date(data.get("transfer_date"), "Transfer date"),
                source=source, season_id=season_id)


def insert_transfer(db, clean, image, actor_id):
    try:
        cur = db.execute(
            "INSERT INTO transfers (season_id, player_name, from_club_name, to_club_name, from_club_id, to_club_id,"
            " fee_amount, kind, transfer_date, image, source, created_by, transfer_status) VALUES (:season_id,:player_name,:from_club_name,"
            ":to_club_name,:from_club_id,:to_club_id,:fee_amount,:kind,:transfer_date,:image,:source,:actor,:transfer_status)",
            {**clean, "image": image, "actor": actor_id})
    except sqlite3.IntegrityError:
        raise ValidationError("This transfer has already been entered (same player, clubs, date and type).")
    return cur.lastrowid


def update_transfer(db, tid, clean, image):
    try:
        db.execute(
            "UPDATE transfers SET season_id=:season_id, player_name=:player_name, from_club_name=:from_club_name,"
            " to_club_name=:to_club_name, from_club_id=:from_club_id, to_club_id=:to_club_id, fee_amount=:fee_amount,"
            " kind=:kind, transfer_date=:transfer_date, image=:image, source=:source, transfer_status=:transfer_status WHERE id=:id",
            {**clean, "image": image, "id": tid})
    except sqlite3.IntegrityError:
        raise ValidationError("Another identical transfer already exists.")
