import json
import os
import re
import sqlite3
from datetime import datetime, timezone

DB_PATH = os.environ.get("INWORDS_DB", "/var/lib/inwords/meditations.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS meditations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT UNIQUE NOT NULL,
    raw_idea TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    duration_minutes INTEGER NOT NULL DEFAULT 5,
    body TEXT NOT NULL,              -- JSON list of paragraphs
    published INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    published_at TEXT
);
"""


def connect():
    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _slugify(title):
    s = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    return s[:60] or "meditation"


def _row(r):
    if r is None:
        return None
    d = dict(r)
    d["body"] = json.loads(d["body"])
    d["published"] = bool(d["published"])
    return d


def create(conn, raw_idea, m):
    base = _slugify(m["title"])
    slug, n = base, 2
    while conn.execute("SELECT 1 FROM meditations WHERE slug=?", (slug,)).fetchone():
        slug, n = f"{base}-{n}", n + 1
    now = _now()
    cur = conn.execute(
        "INSERT INTO meditations (slug, raw_idea, title, summary, duration_minutes, body, "
        "published, created_at, updated_at) VALUES (?,?,?,?,?,?,0,?,?)",
        (slug, raw_idea, m["title"], m["summary"], m["duration_minutes"],
         json.dumps(m["body"]), now, now),
    )
    conn.commit()
    return get(conn, cur.lastrowid)


def get(conn, mid):
    return _row(conn.execute("SELECT * FROM meditations WHERE id=?", (mid,)).fetchone())


def list_all(conn):
    return [_row(r) for r in conn.execute("SELECT * FROM meditations ORDER BY created_at DESC, id DESC")]


# Public reads: these are the ONLY functions the public pages use, and both filter on published=1.
def list_published(conn):
    return [_row(r) for r in conn.execute(
        "SELECT * FROM meditations WHERE published=1 ORDER BY published_at DESC, id DESC")]


def get_published(conn, slug):
    return _row(conn.execute(
        "SELECT * FROM meditations WHERE slug=? AND published=1", (slug,)).fetchone())


def update(conn, mid, fields):
    allowed = {"title", "summary", "duration_minutes", "body"}
    sets, vals = [], []
    for k, v in fields.items():
        if k in allowed:
            sets.append(f"{k}=?")
            vals.append(json.dumps(v) if k == "body" else v)
    if not sets:
        return get(conn, mid)
    sets.append("updated_at=?")
    vals += [_now(), mid]
    conn.execute(f"UPDATE meditations SET {', '.join(sets)} WHERE id=?", vals)
    conn.commit()
    return get(conn, mid)


def set_published(conn, mid, published):
    if published:
        conn.execute("UPDATE meditations SET published=1, published_at=COALESCE(published_at, ?), "
                     "updated_at=? WHERE id=?", (_now(), _now(), mid))
    else:
        conn.execute("UPDATE meditations SET published=0, updated_at=? WHERE id=?", (_now(), mid))
    conn.commit()
    return get(conn, mid)


def delete(conn, mid):
    conn.execute("DELETE FROM meditations WHERE id=?", (mid,))
    conn.commit()
