import io
import os
import tempfile
import unittest

from werkzeug.security import generate_password_hash

from aee import create_app
from aee.db import connect

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = create_app({"DATABASE": os.path.join(self.tmp.name, "t.db"), "UPLOAD_DIR": os.path.join(self.tmp.name, "up"),
                               "SECRET_KEY": "test", "TESTING": True, "RATELIMIT_ENABLED": False})
        db = connect(self.app.config["DATABASE"])
        db.execute("INSERT INTO users (username,email,password_hash,role) VALUES ('boss','boss@x.io',?, 'admin')", (generate_password_hash("correct-horse-1"),))
        db.commit(); db.close()

    def tearDown(self):
        self.tmp.cleanup()

    def q(self, sql, *a):
        db = connect(self.app.config["DATABASE"])
        try:
            return db.execute(sql, a).fetchall()
        finally:
            db.close()

    def client(self):
        c = self.app.test_client()
        with c.session_transaction() as s:
            s["_csrf"] = "tok"
        return c

    def post(self, c, url, data=None, **kw):
        with c.session_transaction() as s:  # the token rotates at login, like a real browser would re-read it
            s.setdefault("_csrf", "tok")
            tok = s["_csrf"]
        d = dict(data or {}); d["_csrf"] = tok
        return c.post(url, data=d, follow_redirects=True, **kw)

    def login(self, ident, pw):
        c = self.client()
        self.post(c, "/login", {"identifier": ident, "password": pw})
        return c

    def admin(self):
        return self.login("boss", "correct-horse-1")

    def register(self, name, pw="password123"):
        c = self.client()
        r = self.post(c, "/register", {"username": name, "email": f"{name}@x.io", "password": pw, "password2": pw})
        return c, r

    def club(self, slug):
        return self.q("SELECT id FROM clubs WHERE slug=?", slug)[0]["id"]

    def season(self, c):
        self.post(c, "/admin/seasons", {"name": "2026/27", "clubs": [self.club("arsenal"), self.club("manchester-united"), self.club("liverpool")]})
        return self.q("SELECT id FROM seasons")[0]["id"]

    def fixture(self, c, sid, home, away, date, status="scheduled", hs="", as_="", comp=1, source="manual_admin"):
        return self.post(c, "/admin/fixtures/new", {"season_id": sid, "competition_id": comp, "home_id": self.club(home), "away_id": self.club(away),
                                                    "match_date": date, "status": status, "home_score": hs, "away_score": as_, "source": source})


class AuthTests(Base):
    def test_register_login_logout(self):
        c, r = self.register("fan_one")
        self.assertIn(b"Welcome to AEE", r.data)
        self.post(c, "/logout")
        self.assertIn(b"Invalid", self.post(self.client(), "/login", {"identifier": "fan_one", "password": "wrong"}).data)
        self.assertEqual(self.post(self.client(), "/login", {"identifier": "fan_one@x.io", "password": "password123"}).status_code, 200)

    def test_password_is_hashed(self):
        self.register("hashme")
        h = self.q("SELECT password_hash FROM users WHERE username='hashme'")[0][0]
        self.assertNotIn("password123", h); self.assertTrue(h.startswith(("scrypt:", "pbkdf2:")))

    def test_reserved_and_duplicate_usernames(self):
        for n in ["AEESports", "aee_sports", "Admin", "AEE_Sport5", "official"]:
            c, r = self.register(n)
            self.assertIn(b"reserved", r.data, n)
        self.register("dup"); c, r = self.register("DUP")
        self.assertIn(b"already registered", r.data)

    def test_official_account_cannot_log_in(self):
        r = self.post(self.client(), "/login", {"identifier": "AEESports", "password": "!"})
        self.assertIn(b"Invalid", r.data)

    def test_csrf_enforced(self):
        c = self.app.test_client()
        self.assertEqual(c.post("/login", data={"identifier": "boss", "password": "correct-horse-1"}).status_code, 400)

    def test_open_redirect_blocked(self):
        c = self.client()
        r = c.post("/login?next=//evil.com", data={"identifier": "boss", "password": "correct-horse-1", "_csrf": "tok"})
        self.assertNotIn("evil.com", r.headers["Location"])

    def test_rate_limit(self):
        self.app.config["RATELIMIT_ENABLED"] = True
        c = self.client()
        for _ in range(5):
            self.post(c, "/login", {"identifier": "nobody", "password": "x"})
        self.assertEqual(self.post(c, "/login", {"identifier": "nobody", "password": "x"}).status_code, 429)

    def test_only_one_admin_possible(self):
        db = connect(self.app.config["DATABASE"])
        with self.assertRaises(Exception):
            db.execute("INSERT INTO users (username,email,password_hash,role) VALUES ('b2','b2@x.io','x','admin')")
        db.close()


class AdminSecurityTests(Base):
    ROUTES = ["/admin/", "/admin/seasons", "/admin/fixtures", "/admin/results", "/admin/teams", "/admin/transfers", "/admin/publish",
              "/admin/news", "/admin/users", "/admin/activity"]

    def test_anonymous_redirected_user_forbidden(self):
        anon = self.client()
        user, _ = self.register("plainuser")
        for r in self.ROUTES:
            self.assertEqual(anon.get(r).status_code, 302, r)
            self.assertEqual(user.get(r).status_code, 403, r)
            self.assertEqual(self.admin().get(r).status_code, 200, r)

    def test_user_cannot_post_to_admin_endpoints(self):
        user, _ = self.register("hacker")
        for url in ["/admin/seasons", "/admin/fixtures/new", "/admin/transfers", "/admin/publish", "/admin/fixtures/1/result"]:
            with user.session_transaction() as s:
                tok = s["_csrf"]
            r = user.post(url, data={"_csrf": tok, "name": "x"})
            self.assertEqual(r.status_code, 403, url)
        self.assertEqual(self.q("SELECT COUNT(*) c FROM seasons")[0]["c"], 0)

    def test_user_cannot_post_as_aeesports(self):
        user, _ = self.register("faker")
        self.post(user, "/post", {"body": "OFFICIAL: I am AEESports", "author_id": 1, "kind": "news", "role": "official"})
        row = self.q("SELECT u.role, p.kind FROM posts p JOIN users u ON u.id=p.author_id WHERE p.body LIKE 'OFFICIAL%'")[0]
        self.assertEqual((row["role"], row["kind"]), ("user", "text"))
        self.assertNotIn(b'class="badge"', user.get("/").data)

    def test_security_headers(self):
        h = self.client().get("/").headers
        self.assertIn("default-src 'self'", h["Content-Security-Policy"]); self.assertEqual(h["X-Frame-Options"], "DENY")


class CareerTests(Base):
    def setUp(self):
        super().setUp()
        self.a = self.admin()
        self.sid = self.season(self.a)

    def test_standings_follow_rules(self):
        self.fixture(self.a, self.sid, "arsenal", "liverpool", "2026-08-15")
        self.fixture(self.a, self.sid, "liverpool", "manchester-united", "2026-08-22")
        self.fixture(self.a, self.sid, "manchester-united", "arsenal", "2026-08-29")
        fx = {r["match_date"]: r["id"] for r in self.q("SELECT id, match_date FROM fixtures")}
        def res(d, h, a):
            self.post(self.a, f"/admin/fixtures/{fx[d]}/result", {"home_score": h, "away_score": a, "match_date": d, "status": "played"})
        res("2026-08-15", "3", "1"); res("2026-08-22", "2", "2"); res("2026-08-29", "0", "1")
        from aee.services.standings import league_table
        db = connect(self.app.config["DATABASE"]); db.row_factory = __import__("sqlite3").Row
        t = league_table(db, self.sid, 1); db.close()
        self.assertEqual(t[0]["club"]["name"], "Arsenal"); self.assertEqual((t[0]["points"], t[0]["gd"], t[0]["gf"]), (6, 3, 4))
        self.assertEqual([r["club"]["name"] for r in t], ["Arsenal", "Manchester United", "Liverpool"])  # 1 pt each, better GD first
        by = {r["club"]["name"]: r for r in t}
        self.assertEqual((by["Liverpool"]["points"], by["Liverpool"]["gd"]), (1, -2))
        self.assertEqual((by["Manchester United"]["points"], by["Manchester United"]["gd"]), (1, -1))

    def test_result_validation(self):
        self.fixture(self.a, self.sid, "arsenal", "liverpool", "2026-08-15")
        fid = self.q("SELECT id FROM fixtures")[0]["id"]
        for bad in [("-1", "2"), ("a", "1"), ("100", "0"), ("", "1")]:
            r = self.post(self.a, f"/admin/fixtures/{fid}/result", {"home_score": bad[0], "away_score": bad[1], "match_date": "2026-08-15", "status": "played"})
            self.assertEqual(self.q("SELECT status FROM fixtures")[0]["status"], "scheduled", bad)
        r = self.post(self.a, "/admin/fixtures/new", {"season_id": self.sid, "competition_id": 1, "home_id": self.club("arsenal"), "away_id": self.club("arsenal"), "match_date": "2026-09-01"})
        self.assertIn(b"must be different", r.data)
        r = self.fixture(self.a, self.sid, "arsenal", "liverpool", "2026-13-45")
        self.assertIn(b"valid date", r.data)

    def test_duplicate_fixture_and_unselected_team(self):
        self.fixture(self.a, self.sid, "arsenal", "liverpool", "2026-08-15")
        self.assertIn(b"already exists", self.fixture(self.a, self.sid, "arsenal", "liverpool", "2026-08-15").data)
        self.post(self.a, "/admin/teams", {"name": "Chelsea", "short_name": "CHE", "primary_color": "#034694"})
        r = self.post(self.a, "/admin/fixtures/new", {"season_id": self.sid, "competition_id": 1, "home_id": self.club("chelsea"), "away_id": self.club("arsenal"), "match_date": "2026-09-01"})
        self.assertIn(b"not one of this season", r.data)

    def test_simulated_never_counts_publicly(self):
        self.fixture(self.a, self.sid, "arsenal", "liverpool", "2026-08-15", "played", "5", "0", source="simulated")
        self.assertNotIn(b"5 \xe2\x80\x93 0", self.client().get("/fixtures").data)
        self.assertNotIn(b"Simulated", self.client().get("/club/arsenal").data)
        from aee.services.standings import league_table
        db = connect(self.app.config["DATABASE"]); db.row_factory = __import__("sqlite3").Row
        self.assertTrue(all(r["played"] == 0 for r in league_table(db, self.sid, 1))); db.close()

    def test_csv_import_atomic_and_dedup(self):
        good = "date,competition,home,away,home_score,away_score\n2026-08-15,Premier League,Arsenal,Liverpool,2,1\n2026-08-22,Premier League,Liverpool,Manchester United,,\n"
        self.post(self.a, "/admin/fixtures/import", {"season_id": self.sid, "format": "csv", "source": "manual_admin", "file": (io.BytesIO(good.encode()), "f.csv")}, content_type="multipart/form-data")
        self.assertEqual(self.q("SELECT COUNT(*) c FROM fixtures")[0]["c"], 2)
        self.assertEqual(self.q("SELECT status FROM fixtures ORDER BY id")[0]["status"], "played")
        r = self.post(self.a, "/admin/fixtures/import", {"season_id": self.sid, "format": "csv", "source": "manual_admin", "file": (io.BytesIO(good.encode()), "f.csv")}, content_type="multipart/form-data")
        self.assertIn(b"2 duplicate", r.data)
        bad = "date,competition,home,away\n2026-09-01,Premier League,Arsenal,Liverpool\n2026-09-02,Premier League,Arsenal,Nobody FC\n"
        r = self.post(self.a, "/admin/fixtures/import", {"season_id": self.sid, "format": "csv", "source": "manual_admin", "file": (io.BytesIO(bad.encode()), "f.csv")}, content_type="multipart/form-data")
        self.assertIn(b"Nothing was imported", r.data); self.assertEqual(self.q("SELECT COUNT(*) c FROM fixtures")[0]["c"], 2)

    def test_transfer_rules_and_duplicates(self):
        t = {"player_name": "Test Striker", "from_club_name": "Ajax", "to_club_name": "Arsenal", "fee": "85m", "kind": "permanent", "transfer_date": "2026-07-01", "source": "manual_admin", "season_id": self.sid}
        self.post(self.a, "/admin/transfers", t, content_type="multipart/form-data")
        self.assertEqual(self.q("SELECT fee_amount FROM transfers")[0]["fee_amount"], 85_000_000)
        self.assertIn(b"already been entered", self.post(self.a, "/admin/transfers", dict(t, player_name="test striker"), content_type="multipart/form-data").data)
        self.assertIn(b"tracked club", self.post(self.a, "/admin/transfers", dict(t, player_name="X", from_club_name="Ajax", to_club_name="Porto"), content_type="multipart/form-data").data)
        self.assertIn(b"must be different", self.post(self.a, "/admin/transfers", dict(t, player_name="Y", from_club_name="Arsenal", to_club_name="arsenal"), content_type="multipart/form-data").data)
        self.assertIn(b"Transfer fee must", self.post(self.a, "/admin/transfers", dict(t, player_name="Z", fee="lots"), content_type="multipart/form-data").data)

    def test_aeesports_publishing_flow(self):
        self.fixture(self.a, self.sid, "arsenal", "liverpool", "2026-08-15", "played", "3", "1")
        fid = self.q("SELECT id FROM fixtures")[0]["id"]
        data = {"kind": "match", "fixture_id": fid, "body": "⚽ AEESports | FULL TIME\n\nArsenal 3–1 Liverpool", "action": "publish"}
        r = self.post(self.a, "/admin/publish", data, content_type="multipart/form-data")
        self.assertIn(b"Tick the confirmation", r.data)
        self.assertEqual(self.q("SELECT COUNT(*) c FROM posts")[0]["c"], 0)
        self.post(self.a, "/admin/publish", dict(data, action="preview"), content_type="multipart/form-data")
        self.assertEqual(self.q("SELECT COUNT(*) c FROM posts")[0]["c"], 0)
        r = self.post(self.a, "/admin/publish", dict(data, confirm_verified="on"), content_type="multipart/form-data")
        row = self.q("SELECT p.status, u.username, u.role FROM posts p JOIN users u ON u.id=p.author_id")[0]
        self.assertEqual((row["status"], row["username"], row["role"]), ("published", "AEESports", "official"))
        anon = self.client().get("/?tab=all").data
        self.assertIn(b"Arsenal", anon); self.assertIn(b'class="badge"', anon)
        self.assertIn(b"already has a post", self.post(self.a, "/admin/publish", dict(data, confirm_verified="on"), content_type="multipart/form-data").data)
        self.assertIn(b"Arsenal", self.client().get("/club/arsenal").data)

    def test_drafts_are_private_and_simulated_blocked(self):
        self.post(self.a, "/admin/publish", {"kind": "news", "body": "Secret draft", "action": "draft"}, content_type="multipart/form-data")
        self.assertNotIn(b"Secret draft", self.client().get("/?tab=all").data)
        self.assertIn(b"Secret draft", self.a.get("/admin/news").data)
        self.fixture(self.a, self.sid, "arsenal", "liverpool", "2026-08-16", "played", "1", "0", source="simulated")
        fid = self.q("SELECT id FROM fixtures")[0]["id"]
        r = self.post(self.a, "/admin/publish", {"kind": "match", "fixture_id": fid, "body": "x", "action": "draft"}, content_type="multipart/form-data")
        self.assertIn(b"Simulated matches cannot", r.data)

    def test_cannot_delete_fixture_with_post(self):
        self.fixture(self.a, self.sid, "arsenal", "liverpool", "2026-08-15", "played", "3", "1")
        fid = self.q("SELECT id FROM fixtures")[0]["id"]
        self.post(self.a, "/admin/publish", {"kind": "match", "fixture_id": fid, "body": "FT", "action": "publish", "confirm_verified": "on"}, content_type="multipart/form-data")
        self.assertIn(b"Delete that post first", self.post(self.a, f"/admin/fixtures/{fid}/delete").data)
        self.assertEqual(self.q("SELECT COUNT(*) c FROM fixtures")[0]["c"], 1)


class SocialAndUploadTests(Base):
    def test_social_flow(self):
        a, _ = self.register("alice"); b, _ = self.register("bob")
        self.post(a, "/post", {"body": "Hello <script>alert(1)</script>"})
        page = b.get("/?tab=all").data
        self.assertNotIn(b"<script>alert(1)</script>", page); self.assertIn(b"&lt;script&gt;", page)
        pid = self.q("SELECT id FROM posts WHERE body LIKE 'Hello%'")[0]["id"]
        self.post(b, f"/post/{pid}/like"); self.post(b, f"/post/{pid}/like")
        self.assertEqual(self.q("SELECT COUNT(*) c FROM likes")[0]["c"], 0)
        self.post(b, f"/post/{pid}/like")
        self.post(b, f"/post/{pid}/comment", {"body": "Nice one"}); self.post(b, f"/post/{pid}/share")
        self.assertEqual(self.q("SELECT COUNT(*) c FROM comments")[0]["c"], 1)
        self.assertEqual(self.q("SELECT COUNT(*) c FROM posts WHERE repost_of_id=?", pid)[0]["c"], 1)
        self.post(b, "/u/alice/follow"); self.assertIn(b"Hello", b.get("/?tab=following").data)
        self.assertEqual(self.post(b, f"/post/{pid}/delete").status_code, 403)
        self.assertEqual(self.q("SELECT COUNT(*) c FROM posts WHERE id=?", pid)[0]["c"], 1)  # bob cannot delete alice's post
        self.post(a, f"/post/{pid}/delete"); self.assertEqual(self.q("SELECT COUNT(*) c FROM posts WHERE id=?", pid)[0]["c"], 0)

    def test_club_follow_filters_following_feed(self):
        a = self.admin(); sid = self.season(a)
        self.fixture(a, sid, "arsenal", "liverpool", "2026-08-15", "played", "2", "0")
        fid = self.q("SELECT id FROM fixtures")[0]["id"]
        self.post(a, "/admin/publish", {"kind": "match", "fixture_id": fid, "body": "Arsenal win!", "action": "publish", "confirm_verified": "on"}, content_type="multipart/form-data")
        u, _ = self.register("clubfan")
        self.post(u, "/u/AEESports/follow")  # auto-followed at registration -> this unfollows
        self.assertNotIn(b"Arsenal win!", u.get("/?tab=following").data)
        self.post(u, "/club/arsenal/follow")
        self.assertIn(b"Arsenal win!", u.get("/?tab=following").data)

    def test_upload_validation(self):
        u, _ = self.register("pic")
        r = self.post(u, "/post", {"body": "img", "image": (io.BytesIO(b"<svg onload=alert(1)>"), "x.png")}, content_type="multipart/form-data")
        self.assertIn(b"Only PNG", r.data)
        r = self.post(u, "/post", {"body": "img", "image": (io.BytesIO(PNG), "x.php")}, content_type="multipart/form-data")
        self.assertIn(b"Posted", r.data)
        path = self.q("SELECT image FROM posts WHERE body='img'")[0]["image"]
        self.assertRegex(path, r"^posts/[0-9a-f]{32}\.png$")
        self.assertEqual(self.client().get("/media/" + path).status_code, 200)
        self.assertEqual(self.client().get("/media/../t.db").status_code, 404)
        r = self.post(u, "/post", {"body": "big", "image": (io.BytesIO(PNG + b"0" * (6 * 1024 * 1024)), "x.png")}, content_type="multipart/form-data")
        self.assertIn(b"too large", r.data)

    def test_profile_and_comment_xss_and_length(self):
        u, _ = self.register("longone")
        r = self.post(u, "/post", {"body": "x" * 501}); self.assertIn(b"at most 500", r.data)
        self.post(u, "/settings", {"bio": "<b>bold</b>", "favorite_club_id": self.club("liverpool")}, content_type="multipart/form-data")
        page = self.client().get("/u/longone").data
        self.assertIn(b"&lt;b&gt;bold", page); self.assertIn(b"Liverpool", page)


class DerbyAndSeedTests(Base):
    def setUp(self):
        super().setUp()
        self.a = self.admin()
        self.sid = self.season(self.a)

    def test_derby_panel_lists_played_derbies_only_between_the_three(self):
        self.fixture(self.a, self.sid, "arsenal", "liverpool", "2026-08-15")
        self.fixture(self.a, self.sid, "liverpool", "manchester-united", "2026-08-22")
        fx = {r["match_date"]: r["id"] for r in self.q("SELECT id, match_date FROM fixtures")}
        page = self.client().get("/").data
        self.assertIn(b"No derby has been played yet", page)  # nothing played: only the "Next" list
        self.assertIn(b"Next", page)
        self.post(self.a, f"/admin/fixtures/{fx['2026-08-15']}/result", {"home_score": "3", "away_score": "1", "match_date": "2026-08-15", "status": "played"})
        page = self.client().get("/").data
        self.assertIn(b"Latest derbies", page); self.assertIn("3 – 1".encode(), page)
        self.assertNotIn(b"No derby has been played yet", page)
        self.assertIn("3 – 1".encode(), self.client().get("/clubs").data)  # panel is on every public page
        self.assertNotIn(b"dv-row", self.a.get("/admin/").data)  # but not in the admin area

    def test_derby_panel_ignores_simulated_and_hides_when_empty(self):
        self.assertNotIn(b'class="panel derbies"', self.client().get("/").data)
        self.fixture(self.a, self.sid, "arsenal", "liverpool", "2026-08-15", status="played", hs="9", as_="0", source="simulated")
        self.assertNotIn(b'class="panel derbies"', self.client().get("/").data)

    def test_seed_premier_league_is_complete_and_repeatable(self):
        import csv
        from aee.seed import seed_premier_league, CSV_PATH
        db = connect(self.app.config["DATABASE"])
        try:
            self.assertEqual(seed_premier_league(db), (17, 380, 0))
            self.assertEqual(seed_premier_league(db), (0, 0, 380))  # second run changes nothing
        finally:
            db.close()
        self.assertEqual(self.q("SELECT COUNT(*) c FROM clubs")[0]["c"], 20)
        self.assertEqual(self.q("SELECT name FROM seasons WHERE is_active=1")[0]["name"], "2025/26")
        sid = self.q("SELECT id FROM seasons WHERE name='2025/26'")[0]["id"]
        self.assertEqual(self.q("SELECT COUNT(*) c FROM season_clubs WHERE season_id=?", sid)[0]["c"], 20)
        self.assertEqual(self.q("SELECT COUNT(*) c FROM fixtures WHERE status='played' AND source='fm_export'")[0]["c"], 216)
        self.assertEqual(self.q("SELECT COUNT(*) c FROM fixtures WHERE status='scheduled'")[0]["c"], 164)
        for r in self.q("SELECT c.name, (SELECT COUNT(*) FROM fixtures f WHERE f.home_club_id=c.id) h,"
                        " (SELECT COUNT(*) FROM fixtures f WHERE f.away_club_id=c.id) a FROM clubs c"):
            self.assertEqual((r["h"], r["a"]), (19, 19), r["name"])
        with open(CSV_PATH, encoding="utf-8") as fh:
            self.assertEqual(len(list(csv.DictReader(fh))), 380)
        from aee.services.standings import league_table
        db = connect(self.app.config["DATABASE"])
        try:
            top = league_table(db, sid, 1)[0]
        finally:
            db.close()
        self.assertEqual((top["club"]["name"], top["played"], top["points"], top["gf"], top["ga"]), ("Arsenal", 22, 57, 55, 12))  # same as the game's table
        page = self.client().get("/").data
        self.assertIn("3 – 2".encode(), page)  # Man Utd 3-2 Liverpool, played in the save
        self.assertIn(b"Latest derbies", page)


if __name__ == "__main__":
    unittest.main()
