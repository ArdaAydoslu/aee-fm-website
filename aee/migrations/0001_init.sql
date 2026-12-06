BEGIN;
CREATE TABLE clubs (
  id INTEGER PRIMARY KEY,
  slug TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL UNIQUE COLLATE NOCASE,
  short_name TEXT NOT NULL,
  primary_color TEXT NOT NULL DEFAULT '#1fd36b',
  crest TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE users (
  id INTEGER PRIMARY KEY,
  username TEXT NOT NULL UNIQUE COLLATE NOCASE,
  email TEXT UNIQUE COLLATE NOCASE,
  password_hash TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('user','admin','official')),
  bio TEXT NOT NULL DEFAULT '',
  avatar TEXT,
  favorite_club_id INTEGER REFERENCES clubs(id) ON DELETE SET NULL,
  is_active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
-- exactly one administrator and one official account can ever exist
CREATE UNIQUE INDEX one_admin ON users(role) WHERE role = 'admin';
CREATE UNIQUE INDEX one_official ON users(role) WHERE role = 'official';

CREATE TABLE competitions (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE COLLATE NOCASE,
  kind TEXT NOT NULL CHECK (kind IN ('league','cup')),
  points_win INTEGER NOT NULL DEFAULT 3,
  points_draw INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE seasons (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE COLLATE NOCASE,
  is_active INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE UNIQUE INDEX one_active_season ON seasons(is_active) WHERE is_active = 1;
CREATE TABLE season_clubs (
  season_id INTEGER NOT NULL REFERENCES seasons(id) ON DELETE CASCADE,
  club_id INTEGER NOT NULL REFERENCES clubs(id) ON DELETE RESTRICT,
  PRIMARY KEY (season_id, club_id)
);
CREATE TABLE fixtures (
  id INTEGER PRIMARY KEY,
  season_id INTEGER NOT NULL REFERENCES seasons(id) ON DELETE CASCADE,
  competition_id INTEGER NOT NULL REFERENCES competitions(id) ON DELETE RESTRICT,
  home_club_id INTEGER NOT NULL REFERENCES clubs(id) ON DELETE RESTRICT,
  away_club_id INTEGER NOT NULL REFERENCES clubs(id) ON DELETE RESTRICT,
  match_date TEXT NOT NULL,
  round_label TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'scheduled' CHECK (status IN ('scheduled','played','postponed','cancelled')),
  home_score INTEGER CHECK (home_score BETWEEN 0 AND 99),
  away_score INTEGER CHECK (away_score BETWEEN 0 AND 99),
  source TEXT NOT NULL DEFAULT 'manual_admin' CHECK (source IN ('manual_admin','fm_export','simulated')),
  created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK (home_club_id != away_club_id),
  CHECK ((status = 'played' AND home_score IS NOT NULL AND away_score IS NOT NULL)
      OR (status != 'played' AND home_score IS NULL AND away_score IS NULL)),
  UNIQUE (season_id, competition_id, home_club_id, away_club_id, match_date)
);
CREATE INDEX fixtures_season ON fixtures(season_id, competition_id, status);
CREATE TABLE transfers (
  id INTEGER PRIMARY KEY,
  season_id INTEGER REFERENCES seasons(id) ON DELETE SET NULL,
  player_name TEXT NOT NULL COLLATE NOCASE,
  from_club_name TEXT NOT NULL COLLATE NOCASE,
  to_club_name TEXT NOT NULL COLLATE NOCASE,
  from_club_id INTEGER REFERENCES clubs(id) ON DELETE RESTRICT,
  to_club_id INTEGER REFERENCES clubs(id) ON DELETE RESTRICT,
  fee_amount INTEGER CHECK (fee_amount IS NULL OR fee_amount >= 0),
  kind TEXT NOT NULL DEFAULT 'permanent' CHECK (kind IN ('permanent','loan')),
  transfer_date TEXT NOT NULL,
  image TEXT,
  source TEXT NOT NULL DEFAULT 'manual_admin' CHECK (source IN ('manual_admin','fm_export','simulated')),
  created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK (from_club_name != to_club_name),
  UNIQUE (player_name, from_club_name, to_club_name, transfer_date, kind)
);
CREATE TABLE posts (
  id INTEGER PRIMARY KEY,
  author_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
  kind TEXT NOT NULL DEFAULT 'text' CHECK (kind IN ('text','match','transfer','news')),
  body TEXT NOT NULL DEFAULT '',
  image TEXT,
  fixture_id INTEGER REFERENCES fixtures(id) ON DELETE RESTRICT,
  transfer_id INTEGER REFERENCES transfers(id) ON DELETE RESTRICT,
  club_id INTEGER REFERENCES clubs(id) ON DELETE SET NULL,
  repost_of_id INTEGER REFERENCES posts(id) ON DELETE CASCADE,
  status TEXT NOT NULL DEFAULT 'published' CHECK (status IN ('draft','published')),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  published_at TEXT,
  edited_at TEXT
);
CREATE INDEX posts_feed ON posts(status, id DESC);
CREATE INDEX posts_author ON posts(author_id, id DESC);
CREATE UNIQUE INDEX repost_once ON posts(author_id, repost_of_id) WHERE repost_of_id IS NOT NULL;
CREATE UNIQUE INDEX official_match_once ON posts(fixture_id) WHERE kind = 'match';
CREATE UNIQUE INDEX official_transfer_once ON posts(transfer_id) WHERE kind = 'transfer';
CREATE TABLE likes (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  post_id INTEGER NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
  PRIMARY KEY (user_id, post_id)
);
CREATE TABLE comments (
  id INTEGER PRIMARY KEY,
  post_id INTEGER NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
  author_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  body TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE follows (
  follower_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  followee_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  PRIMARY KEY (follower_id, followee_id),
  CHECK (follower_id != followee_id)
);
CREATE TABLE club_follows (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  club_id INTEGER NOT NULL REFERENCES clubs(id) ON DELETE CASCADE,
  PRIMARY KEY (user_id, club_id)
);
CREATE TABLE activity_log (
  id INTEGER PRIMARY KEY,
  actor_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
  action TEXT NOT NULL,
  entity TEXT NOT NULL,
  entity_id INTEGER,
  detail TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Reference data only (no sample content): the three tracked clubs and competitions.
INSERT INTO clubs (slug, name, short_name, primary_color) VALUES
  ('arsenal', 'Arsenal', 'ARS', '#d6121f'),
  ('manchester-united', 'Manchester United', 'MUN', '#c4161c'),
  ('liverpool', 'Liverpool', 'LIV', '#a60f2d');
INSERT INTO competitions (name, kind) VALUES
  ('Premier League', 'league'), ('FA Cup', 'cup'), ('EFL Cup', 'cup'),
  ('Champions League', 'cup'), ('Europa League', 'cup');
-- Official account: no usable password, cannot log in; posts are published by the admin only.
INSERT INTO users (username, email, password_hash, role, bio)
  VALUES ('AEESports', NULL, '!', 'official',
          'Official AEE news desk. Every post is manually verified against the career data entered in AEE.');
COMMIT;
