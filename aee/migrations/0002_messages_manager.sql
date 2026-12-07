BEGIN;
ALTER TABLE users ADD COLUMN managed_club_id INTEGER REFERENCES clubs(id) ON DELETE SET NULL;
CREATE TABLE direct_messages (id INTEGER PRIMARY KEY, sender_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, recipient_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, body TEXT NOT NULL CHECK(length(body) BETWEEN 1 AND 2000), created_at TEXT NOT NULL DEFAULT (datetime('now')), CHECK(sender_id != recipient_id));
CREATE INDEX dm_sender ON direct_messages(sender_id,recipient_id,id);
CREATE INDEX dm_recipient ON direct_messages(recipient_id,sender_id,id);
COMMIT;
