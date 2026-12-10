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
    published_at TEXT               -- when it goes (or went) live, UTC ISO; may be in the future
);
"""
# Columns added after the first version; added in place on startup.
EXTRA_COLUMNS = {
    "source": "TEXT NOT NULL DEFAULT 'idea'",   # 'idea' or 'book'
    "source_section": "TEXT NOT NULL DEFAULT ''",
}


def connect():
    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    have = {r["name"] for r in conn.execute("PRAGMA table_info(meditations)")}
    for col, decl in EXTRA_COLUMNS.items():
        if col not in have:
            conn.execute(f"ALTER TABLE meditations ADD COLUMN {col} {decl}")
    conn.commit()
    return conn


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def to_utc_iso(value):
    """Parse an ISO timestamp (with offset or Z) and return it normalized to UTC, same format as now_iso()."""
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("timestamp needs a timezone")
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def _slugify(title):
    s = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    return s[:60] or "meditation"


def _row(r):
    if r is None:
        return None
    d = dict(r)
    d["body"] = json.loads(d["body"])
    d["published"] = bool(d["published"])
    if not d["published"]:
        d["status"] = "draft"
    elif d["published_at"] and d["published_at"] > now_iso():
        d["status"] = "scheduled"
    else:
        d["status"] = "live"
    return d


def create(conn, raw_idea, m, source="idea", source_section=""):
    base = _slugify(m["title"])
    slug, n = base, 2
    while conn.execute("SELECT 1 FROM meditations WHERE slug=?", (slug,)).fetchone():
        slug, n = f"{base}-{n}", n + 1
    now = now_iso()
    cur = conn.execute(
        "INSERT INTO meditations (slug, raw_idea, title, summary, duration_minutes, body, "
        "published, created_at, updated_at, source, source_section) VALUES (?,?,?,?,?,?,0,?,?,?,?)",
        (slug, raw_idea, m["title"], m["summary"], m["duration_minutes"],
         json.dumps(m["body"]), now, now, source, source_section),
    )
    conn.commit()
    return get(conn, cur.lastrowid)


def get(conn, mid):
    return _row(conn.execute("SELECT * FROM meditations WHERE id=?", (mid,)).fetchone())


def list_all(conn):
    return [_row(r) for r in conn.execute("SELECT * FROM meditations ORDER BY created_at DESC, id DESC")]


def book_sections_used(conn):
    return [r[0] for r in conn.execute(
        "SELECT DISTINCT source_section FROM meditations WHERE source='book' AND source_section!=''")]


# Public reads: these are the ONLY functions the public pages use. A meditation is public only when
# it's switched on AND its go-live time has passed (scheduled ones stay hidden until then).
_PUBLIC = "published=1 AND published_at IS NOT NULL AND published_at <= ?"


def list_published(conn):
    return [_row(r) for r in conn.execute(
        f"SELECT * FROM meditations WHERE {_PUBLIC} ORDER BY published_at DESC, id DESC", (now_iso(),))]


def get_published(conn, slug):
    return _row(conn.execute(
        f"SELECT * FROM meditations WHERE slug=? AND {_PUBLIC}", (slug, now_iso())).fetchone())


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
    vals += [now_iso(), mid]
    conn.execute(f"UPDATE meditations SET {', '.join(sets)} WHERE id=?", vals)
    conn.commit()
    return get(conn, mid)


def set_draft(conn, mid):
    conn.execute("UPDATE meditations SET published=0, published_at=NULL, updated_at=? WHERE id=?",
                 (now_iso(), mid))
    conn.commit()
    return get(conn, mid)


def set_live(conn, mid, at=None):
    """Go live now (at=None) or at a UTC ISO time, which may be in the future."""
    conn.execute("UPDATE meditations SET published=1, published_at=?, updated_at=? WHERE id=?",
                 (at or now_iso(), now_iso(), mid))
    conn.commit()
    return get(conn, mid)


def delete(conn, mid):
    conn.execute("DELETE FROM meditations WHERE id=?", (mid,))
    conn.commit()
