PRAGMA foreign_keys = ON;

-- 1行1人。Discordがユーザーに割り振ったIDを保存する想定。
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY NOT NULL
);
-- 趣味をタイトルとIDで管理する。作成されたものはcreated...で作成したユーザーを管理する。
CREATE TABLE IF NOT EXISTS interests (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    created_by_user_id TEXT UNIQUE REFERENCES users (id)
);
-- ユーザーが選んだ趣味をユーザーのIDとともに保存する
CREATE TABLE IF NOT EXISTS user_interests (
    user_id TEXT NOT NULL REFERENCES users (id),
    interest_id INTEGER NOT NULL REFERENCES interests (id),
    PRIMARY KEY (user_id, interest_id)
);
-- 趣味を指定し、これから作るマッチングに参加したいという希望を保存。
CREATE TABLE IF NOT EXISTS participation_requests (
    user_id TEXT NOT NULL,
    interest_id INTEGER NOT NULL,
    requested_at INTEGER NOT NULL,
    PRIMARY KEY (user_id, interest_id), -- 主キーとして指定している。
    FOREIGN KEY (user_id, interest_id) REFERENCES user_interests (user_id, interest_id)
);
-- pending は仮確保、confirmed は成立、cancelled は仮確保の解除を表す。
CREATE TABLE IF NOT EXISTS exchange_groups (
    id INTEGER PRIMARY KEY,
    interest_id INTEGER NOT NULL REFERENCES interests (id),
    discord_channel_id TEXT UNIQUE,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'confirmed', 'cancelled'))
);
-- グループの編成結果を保存する。
CREATE TABLE IF NOT EXISTS group_memberships (
    group_id INTEGER NOT NULL REFERENCES exchange_groups (id),
    user_id TEXT NOT NULL REFERENCES users (id),
    PRIMARY KEY (group_id, user_id)
);
