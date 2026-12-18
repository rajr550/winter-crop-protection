CREATE TABLE IF NOT EXISTS m2_threads (
 conversation TEXT PRIMARY KEY, farmer TEXT NOT NULL, farm TEXT NOT NULL,
 incident TEXT, last_seq BIGINT NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS m2_messages (
 conversation TEXT NOT NULL REFERENCES m2_threads(conversation),
 seq BIGINT NOT NULL, id TEXT UNIQUE NOT NULL, kind TEXT NOT NULL,
 body TEXT NOT NULL, PRIMARY KEY(conversation, seq)
);
CREATE TABLE IF NOT EXISTS m2_receipts (
 event TEXT PRIMARY KEY, farmer TEXT NOT NULL, position BIGINT NOT NULL,
 work_key TEXT NOT NULL, UNIQUE(farmer, position), UNIQUE(farmer, work_key)
);
CREATE TABLE IF NOT EXISTS m2_outbox (
 id TEXT PRIMARY KEY, farmer TEXT NOT NULL, body TEXT NOT NULL,
 created TEXT NOT NULL, delivered INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS m2_approvals (
 id TEXT PRIMARY KEY, conversation TEXT NOT NULL, message TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS m2_effects (
 id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, outcome TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS m2_memory (
 farmer TEXT PRIMARY KEY, language TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS m2_review (
 event TEXT PRIMARY KEY, incident TEXT, reason TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS m2_followups (
 id TEXT PRIMARY KEY, conversation TEXT NOT NULL, seq BIGINT NOT NULL,
 due TEXT NOT NULL, active INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS m2_pending ON m2_outbox(delivered, created);
CREATE TABLE IF NOT EXISTS m2_publications (
 id TEXT PRIMARY KEY, plan TEXT NOT NULL, version BIGINT NOT NULL, assessment TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS m2_limits (
 conversation TEXT PRIMARY KEY REFERENCES m2_threads(conversation), body TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS m2_pending_limits (
 confirmation TEXT PRIMARY KEY, conversation TEXT NOT NULL REFERENCES m2_threads(conversation),
 body TEXT NOT NULL
);
