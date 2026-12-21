CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    name TEXT NOT NULL,
    team TEXT NOT NULL,
    avatar TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('employee', 'admin')),
    active BOOLEAN NOT NULL DEFAULT TRUE CHECK (active IN (0, 1))
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY NOT NULL,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS sessions_expiry ON sessions(expires_at);

-- A deleted ID must never point to a newer post in the audit log.
CREATE TABLE IF NOT EXISTS kudos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sender_id INTEGER NOT NULL REFERENCES users(id),
    recipient_id INTEGER NOT NULL REFERENCES users(id),
    message TEXT NOT NULL CHECK (length(trim(message)) BETWEEN 1 AND 500),
    badge TEXT NOT NULL DEFAULT 'star'
        CHECK (badge IN ('star', 'heart', 'flower', 'bolt', 'trophy', 'rocket')),
    created_at INTEGER NOT NULL,
    is_visible BOOLEAN NOT NULL DEFAULT TRUE CHECK (is_visible IN (0, 1)),
    moderated_by INTEGER REFERENCES users(id),
    moderated_at INTEGER,
    reason_for_moderation TEXT,
    CHECK (sender_id <> recipient_id),
    CHECK (
        (is_visible AND moderated_by IS NULL AND moderated_at IS NULL
            AND reason_for_moderation IS NULL)
        OR (NOT is_visible AND moderated_by IS NOT NULL AND moderated_at IS NOT NULL
            AND reason_for_moderation IS NOT NULL
            AND length(trim(reason_for_moderation)) BETWEEN 1 AND 200)
    )
);
CREATE INDEX IF NOT EXISTS kudos_feed ON kudos(is_visible, id DESC);
CREATE INDEX IF NOT EXISTS kudos_sent ON kudos(sender_id, is_visible, id DESC);
CREATE INDEX IF NOT EXISTS kudos_received ON kudos(recipient_id, is_visible, id DESC);

-- An administrator deleting a post must not reset the sender's limits.
CREATE TABLE IF NOT EXISTS submission_window (
    sender_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    fingerprint BLOB NOT NULL,
    expires_at INTEGER NOT NULL,
    PRIMARY KEY (sender_id, fingerprint)
);
CREATE INDEX IF NOT EXISTS submission_expiry ON submission_window(expires_at);

CREATE TABLE IF NOT EXISTS hearts (
    kudos_id INTEGER NOT NULL REFERENCES kudos(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    PRIMARY KEY (kudos_id, user_id)
);

-- The post reference deliberately survives deletion. No text is copied here.
CREATE TABLE IF NOT EXISTS moderation_log (
    id INTEGER PRIMARY KEY,
    kudos_id INTEGER NOT NULL,
    actor_id INTEGER NOT NULL REFERENCES users(id),
    action TEXT NOT NULL CHECK (action IN ('hide', 'restore', 'delete')),
    created_at INTEGER NOT NULL
);
