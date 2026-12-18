import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone

from .config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    code TEXT UNIQUE NOT NULL,
    name TEXT DEFAULT '',
    email TEXT DEFAULT '',
    text_size INTEGER DEFAULT 100,
    font TEXT DEFAULT 'Garamond',
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS magazines (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    interval TEXT DEFAULT 'week',
    page_limit INTEGER DEFAULT 1,
    orientation TEXT DEFAULT 'portrait',
    prefs TEXT DEFAULT '{}',
    created_at TEXT,
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS subscriptions (
    id INTEGER PRIMARY KEY,
    magazine_id INTEGER NOT NULL REFERENCES magazines(id) ON DELETE CASCADE,
    username TEXT NOT NULL,
    rank INTEGER DEFAULT 3,
    content_types TEXT,
    created_at TEXT,
    UNIQUE(magazine_id, username)
);
CREATE TABLE IF NOT EXISTS groups (
    id INTEGER PRIMARY KEY,
    magazine_id INTEGER NOT NULL REFERENCES magazines(id) ON DELETE CASCADE,
    name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS creators (
    username TEXT PRIMARY KEY,
    full_name TEXT DEFAULT '',
    status TEXT DEFAULT 'queued',
    error TEXT DEFAULT '',
    last_fetched_at TEXT,
    post_count INTEGER DEFAULT 0,
    source TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS posts (
    shortcode TEXT PRIMARY KEY,
    username TEXT NOT NULL,
    taken_at TEXT NOT NULL,
    caption TEXT DEFAULT '',
    likes INTEGER DEFAULT 0,
    comments INTEGER DEFAULT 0,
    typename TEXT DEFAULT '',
    is_video INTEGER DEFAULT 0,
    image_file TEXT,
    accessibility TEXT DEFAULT '',
    url TEXT DEFAULT '',
    fetched_at TEXT
);
CREATE INDEX IF NOT EXISTS posts_user ON posts(username, taken_at);
CREATE TABLE IF NOT EXISTS post_labels (
    shortcode TEXT PRIMARY KEY,
    kind TEXT,
    life_event REAL DEFAULT 0,
    holiday REAL DEFAULT 0,
    description TEXT DEFAULT '',
    source TEXT,
    labelled_at TEXT
);
CREATE TABLE IF NOT EXISTS post_vectors (
    shortcode TEXT PRIMARY KEY,
    model TEXT NOT NULL,
    vec BLOB NOT NULL  -- float16 unit vector (embed.py), per model
);
CREATE TABLE IF NOT EXISTS theme_vectors (
    key TEXT PRIMARY KEY,  -- hash of model and a description's theme
    vec BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS prompt_intents (
    prompt_hash TEXT PRIMARY KEY,
    intent TEXT NOT NULL,  -- JSON: what a free-text description asks for (llm.prompt_intent)
    source TEXT
);
CREATE TABLE IF NOT EXISTS relevance (
    shortcode TEXT NOT NULL,
    prompt_hash TEXT NOT NULL,
    score REAL,
    reason TEXT DEFAULT '',
    source TEXT,
    PRIMARY KEY(shortcode, prompt_hash)
);
CREATE TABLE IF NOT EXISTS issues (
    id INTEGER PRIMARY KEY,
    magazine_id INTEGER NOT NULL REFERENCES magazines(id) ON DELETE CASCADE,
    number INTEGER,
    created_at TEXT,
    window_start TEXT,
    window_end TEXT,
    pdf_file TEXT,
    thumb_file TEXT,
    n_posts INTEGER,
    trigger TEXT,
    details TEXT
);
CREATE TABLE IF NOT EXISTS mail_recipients (  -- a magazine's mailing list (mailer.py)
    id INTEGER PRIMARY KEY,
    magazine_id INTEGER NOT NULL REFERENCES magazines(id) ON DELETE CASCADE,
    email TEXT NOT NULL,
    status TEXT DEFAULT 'pending',  -- pending (invited), active (confirmed), unsubscribed
    token TEXT UNIQUE NOT NULL,     -- in the confirm and unsubscribe links
    created_at TEXT,
    invited_at TEXT,
    confirmed_at TEXT,
    UNIQUE(magazine_id, email)
);
CREATE TABLE IF NOT EXISTS issue_mails (  -- who got which issue, so an issue is not sent twice
    id INTEGER PRIMARY KEY,
    issue_id INTEGER NOT NULL REFERENCES issues(id) ON DELETE CASCADE,
    recipient_id INTEGER NOT NULL REFERENCES mail_recipients(id) ON DELETE CASCADE,
    sent_at TEXT,
    error TEXT  -- NULL = delivered to the mail service
);
CREATE TABLE IF NOT EXISTS study_log (  -- each version's settings, saved whenever the participant moves on
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    code TEXT,
    version TEXT,            -- A, B or C: the version that was left
    to_version TEXT,
    magazine_id INTEGER,
    prefs TEXT,              -- what that version's ranking used (study.apply)
    levels TEXT,             -- {username: level 5/3/1}
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS label_jobs (  -- labelling the whole pool in one Message Batch (labelling.py)
    id INTEGER PRIMARY KEY,
    batch_id TEXT,
    model TEXT,
    trial INTEGER DEFAULT 0,  -- 1: a sample to check the labels first
    shortcodes TEXT,          -- JSON list
    status TEXT,              -- running, imported, failed
    counts TEXT,              -- JSON: succeeded, errored, ...
    error TEXT,
    created_at TEXT,
    ended_at TEXT
);
CREATE TABLE IF NOT EXISTS usage (
    month TEXT PRIMARY KEY,  -- e.g. 2026-12
    results INTEGER DEFAULT 0  -- results billed by the scraping service
);
"""

_local = threading.local()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def parse_dt(s: str) -> datetime:
    dt = datetime.fromisoformat(s)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def conn() -> sqlite3.Connection:
    c = getattr(_local, "conn", None)
    if c is None:
        c = sqlite3.connect(DB_PATH, timeout=30, isolation_level=None)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA foreign_keys=ON")
        _local.conn = c
    return c


@contextmanager
def tx():
    c = conn()
    c.execute("BEGIN IMMEDIATE")
    try:
        yield c
        c.execute("COMMIT")
    except Exception:
        c.execute("ROLLBACK")
        raise


def init_db():
    c = conn()
    c.executescript(SCHEMA)
    if "lang" not in [r["name"] for r in c.execute("PRAGMA table_info(users)")]:
        c.execute("ALTER TABLE users ADD COLUMN lang TEXT DEFAULT ''")
    if "topics" not in [r["name"] for r in c.execute("PRAGMA table_info(post_labels)")]:
        c.execute("ALTER TABLE post_labels ADD COLUMN topics TEXT")  # NULL = labelled before topics existed
        c.execute("ALTER TABLE post_labels ADD COLUMN sponsored INTEGER DEFAULT 0")
    if "group_id" not in [r["name"] for r in c.execute("PRAGMA table_info(subscriptions)")]:
        c.execute("ALTER TABLE subscriptions ADD COLUMN group_id INTEGER REFERENCES groups(id) ON DELETE SET NULL")
    if "orientation" not in [r["name"] for r in c.execute("PRAGMA table_info(magazines)")]:
        c.execute("ALTER TABLE magazines ADD COLUMN orientation TEXT DEFAULT 'portrait'")
    if "study_step" not in [r["name"] for r in c.execute("PRAGMA table_info(users)")]:
        c.execute("ALTER TABLE users ADD COLUMN study_step INTEGER DEFAULT 0")  # 0..2: which version of the study
    if c.execute("PRAGMA user_version").fetchone()[0] < 1:
        # one-off: profiles cut short by the old pinned-post bug are loaded again
        c.execute("UPDATE creators SET status='queued', last_fetched_at=NULL WHERE source='instagram' AND post_count<6")
        c.execute("PRAGMA user_version=1")
    if c.execute("PRAGMA user_version").fetchone()[0] < 2:
        # two issues printed at the same moment could get the same number: renumber, then forbid it
        for m in c.execute("SELECT magazine_id FROM issues GROUP BY magazine_id, number HAVING COUNT(*) > 1").fetchall():
            for n, (iid,) in enumerate(c.execute("SELECT id FROM issues WHERE magazine_id=? ORDER BY id", (m[0],)).fetchall(), 1):
                c.execute("UPDATE issues SET number=? WHERE id=?", (n, iid))
        c.execute("CREATE UNIQUE INDEX IF NOT EXISTS issues_number ON issues(magazine_id, number)")
        c.execute("PRAGMA user_version=2")
    if c.execute("PRAGMA user_version").fetchone()[0] < 3:
        # creators are ordered as a priority list (replaces the 1-5 rank), with an optional cap per issue
        cols = [r["name"] for r in c.execute("PRAGMA table_info(subscriptions)")]
        if "position" not in cols:
            c.execute("ALTER TABLE subscriptions ADD COLUMN position INTEGER")
        if "max_posts" not in cols:
            c.execute("ALTER TABLE subscriptions ADD COLUMN max_posts INTEGER")  # NULL = no limit
        for (mid,) in c.execute("SELECT DISTINCT magazine_id FROM subscriptions").fetchall():
            ids = c.execute("SELECT id FROM subscriptions WHERE magazine_id=? ORDER BY rank DESC, username", (mid,)).fetchall()
            for pos, (sid,) in enumerate(ids):
                c.execute("UPDATE subscriptions SET position=? WHERE id=?", (pos, sid))
        c.execute("PRAGMA user_version=3")
    if c.execute("PRAGMA user_version").fetchone()[0] < 4:
        # each creator now brings its 30 newest posts (was 4): load everyone in full once more
        c.execute("UPDATE creators SET last_fetched_at=NULL WHERE source='instagram'")
        c.execute("PRAGMA user_version=4")
    if c.execute("PRAGMA user_version").fetchone()[0] < 5:
        # "local" news merged into "news": rename it in stored labels; parsed prompts are worked out again
        from .topics import norm_topics
        for sc, t in c.execute("SELECT shortcode, topics FROM post_labels WHERE topics LIKE '%\"local\"%'").fetchall():
            c.execute("UPDATE post_labels SET topics=? WHERE shortcode=?", (json.dumps(norm_topics(json.loads(t))), sc))
        c.execute("DELETE FROM prompt_intents")
        c.execute("DELETE FROM relevance")
        c.execute("PRAGMA user_version=5")
    if c.execute("PRAGMA user_version").fetchone()[0] < 6:
        # participants can remove an issue from their list; it stays in the data for the study
        if "hidden_at" not in [r[1] for r in c.execute("PRAGMA table_info(issues)")]:
            c.execute("ALTER TABLE issues ADD COLUMN hidden_at TEXT")
        c.execute("PRAGMA user_version=6")
    if c.execute("PRAGMA user_version").fetchone()[0] < 7:
        # which model labelled a post, so labelling the pool again skips posts this model already did
        if "label_model" not in [r[1] for r in c.execute("PRAGMA table_info(post_labels)")]:
            c.execute("ALTER TABLE post_labels ADD COLUMN label_model TEXT")
        c.execute("PRAGMA user_version=7")
    if c.execute("PRAGMA user_version").fetchone()[0] < 8:
        # mailing lists: a magazine can email each new issue to people who confirmed (mailer.py)
        if "auto_mail" not in [r[1] for r in c.execute("PRAGMA table_info(magazines)")]:
            c.execute("ALTER TABLE magazines ADD COLUMN auto_mail INTEGER DEFAULT 0")
        c.execute("PRAGMA user_version=8")


def backup(dest) -> None:
    """A consistent copy of the database while it is in use."""
    out = sqlite3.connect(dest)
    try:
        conn().backup(out)
    finally:
        out.close()


def q(sql: str, params=()) -> list[dict]:
    return [dict(r) for r in conn().execute(sql, params).fetchall()]


def q1(sql: str, params=()) -> dict | None:
    r = conn().execute(sql, params).fetchone()
    return dict(r) if r else None


def ex(sql: str, params=()) -> int:
    cur = conn().execute(sql, params)
    return cur.lastrowid


def jload(s, default):
    if not s:
        return default
    try:
        return json.loads(s)
    except (TypeError, ValueError):
        return default
