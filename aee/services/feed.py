from .common import fmt_fee
from .fixtures import get_fixture
from .transfers import get_transfer

PAGE = 20

BASE = """
SELECT p.*, u.username, u.role, u.avatar,
  (SELECT COUNT(*) FROM likes l WHERE l.post_id = p.id) AS likes,
  (SELECT COUNT(*) FROM comments c WHERE c.post_id = p.id) AS comments,
  (SELECT COUNT(*) FROM posts r WHERE r.repost_of_id = p.id AND r.status = 'published') AS reposts,
  EXISTS(SELECT 1 FROM likes l WHERE l.post_id = p.id AND l.user_id = :me) AS liked,
  EXISTS(SELECT 1 FROM posts r WHERE r.repost_of_id = p.id AND r.author_id = :me) AS reposted
FROM posts p JOIN users u ON u.id = p.author_id
"""

FOLLOWING = """ AND (p.author_id = :me
  OR p.author_id IN (SELECT followee_id FROM follows WHERE follower_id = :me)
  OR p.club_id IN (SELECT club_id FROM club_follows WHERE user_id = :me)
  OR p.fixture_id IN (SELECT f.id FROM fixtures f WHERE f.home_club_id IN (SELECT club_id FROM club_follows WHERE user_id = :me)
                       OR f.away_club_id IN (SELECT club_id FROM club_follows WHERE user_id = :me))
  OR p.transfer_id IN (SELECT t.id FROM transfers t WHERE t.from_club_id IN (SELECT club_id FROM club_follows WHERE user_id = :me)
                       OR t.to_club_id IN (SELECT club_id FROM club_follows WHERE user_id = :me))) """


def attach(db, row, depth=0, me=0):
    p = dict(row)
    p["fixture"] = None
    p["transfer"] = None
    p["original"] = None
    if p["fixture_id"]:
        f = get_fixture(db, p["fixture_id"])
        p["fixture"] = dict(f) if f else None
    if p["transfer_id"]:
        t = get_transfer(db, p["transfer_id"])
        if t:
            p["transfer"] = dict(t)
            p["transfer"]["fee_text"] = fmt_fee(t["fee_amount"], t["kind"])
    if p["repost_of_id"] and depth == 0:
        o = db.execute(BASE + " WHERE p.id = :id AND p.status = 'published'", {"me": me, "id": p["repost_of_id"]}).fetchone()
        p["original"] = attach(db, o, 1, me) if o else None
    return p


def query_posts(db, me, where="", params=None, before=None, limit=PAGE):
    me = me or 0
    sql = BASE + " WHERE p.status = 'published' " + where
    args = {"me": me, **(params or {})}
    if before:
        sql += " AND p.id < :before"
        args["before"] = before
    sql += " ORDER BY p.id DESC LIMIT :lim"
    args["lim"] = limit + 1
    rows = db.execute(sql, args).fetchall()
    more = len(rows) > limit
    return [attach(db, r, 0, me) for r in rows[:limit]], (rows[limit - 1]["id"] if more else None)


def timeline(db, me, tab, before=None):
    if tab == "following" and me:
        return query_posts(db, me, FOLLOWING, before=before)
    if tab == "official":
        return query_posts(db, me, "AND u.role = 'official'", before=before)
    return query_posts(db, me, before=before)


def club_news(db, me, club_id, limit=10):
    where = """AND u.role = 'official' AND (p.club_id = :cid
        OR p.fixture_id IN (SELECT id FROM fixtures WHERE home_club_id = :cid OR away_club_id = :cid)
        OR p.transfer_id IN (SELECT id FROM transfers WHERE from_club_id = :cid OR to_club_id = :cid))"""
    return query_posts(db, me, where, {"cid": club_id}, limit=limit)[0]
