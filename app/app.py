"""inwords meditations: private drafting page + public page for published meditations.

Public:  GET /meditations/            published meditations only
         GET /meditations/<slug>      one published meditation (404 if draft)
Private: /admin/...                   HTTP Basic auth, checked here in the app
"""
import hmac
import os
from functools import wraps

from flask import Flask, Response, abort, g, jsonify, render_template, request
from werkzeug.security import check_password_hash

import book
import db
from formatter import FormatError, format_meditation, suggest_from_book

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 60 * 1024 * 1024  # room for the book PDF

ADMIN_USER = os.environ.get("ADMIN_USER", "akiva")
ADMIN_PASSWORD_HASH = os.environ.get("ADMIN_PASSWORD_HASH", "")


def conn():
    if "db" not in g:
        g.db = db.connect()
    return g.db


@app.teardown_appcontext
def _close(_exc):
    c = g.pop("db", None)
    if c is not None:
        c.close()


def admin_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        auth = request.authorization
        ok = (
            ADMIN_PASSWORD_HASH
            and auth is not None
            and auth.type == "basic"
            and hmac.compare_digest(auth.username or "", ADMIN_USER)
            and check_password_hash(ADMIN_PASSWORD_HASH, auth.password or "")
        )
        if not ok:
            return Response("Sign in required.", 401,
                            {"WWW-Authenticate": 'Basic realm="inwords admin", charset="UTF-8"'})
        # Browsers resend Basic auth on cross-site requests, so writes must carry a header that a
        # cross-site form can't set (this blocks CSRF).
        if request.method != "GET" and request.headers.get("X-Requested-With") != "inwords-admin":
            abort(403)
        return view(*args, **kwargs)
    return wrapper


@app.after_request
def _headers(resp):
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "same-origin")
    if request.path.startswith("/admin"):
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["X-Robots-Tag"] = "noindex, nofollow"
        resp.headers["X-Frame-Options"] = "DENY"
    return resp


# ---------- public ----------

@app.get("/meditations/")
def public_list():
    return render_template("list.html", meditations=db.list_published(conn()))


@app.get("/meditations/<slug>")
def public_one(slug):
    m = db.get_published(conn(), slug)
    if m is None:
        abort(404)
    return render_template("meditation.html", m=m)


# ---------- admin ----------

@app.get("/admin/")
@admin_required
def admin_page():
    return render_template("admin.html")


@app.get("/admin/api/meditations")
@admin_required
def api_list():
    return jsonify(db.list_all(conn()))


@app.post("/admin/api/meditations")
@admin_required
def api_create():
    raw = ((request.get_json(silent=True) or {}).get("idea") or "").strip()
    if not raw:
        return jsonify(error="Type an idea first."), 400
    try:
        formatted = format_meditation(raw)
    except FormatError as e:
        return jsonify(error=str(e)), 502
    return jsonify(db.create(conn(), raw, formatted)), 201


@app.get("/admin/api/book")
@admin_required
def api_book_info():
    return jsonify(book=book.info(), sections_used=db.book_sections_used(conn()))


@app.post("/admin/api/book")
@admin_required
def api_book_upload():
    f = request.files.get("pdf")
    if f is None or not f.filename:
        return jsonify(error="Choose a PDF first."), 400
    try:
        meta = book.save_pdf(f.filename, f.read(), db.now_iso())
    except book.BookError as e:
        return jsonify(error=str(e)), 400
    return jsonify(book=meta, sections_used=db.book_sections_used(conn()))


@app.post("/admin/api/book/suggest")
@admin_required
def api_book_suggest():
    text = book.text()
    if not text:
        return jsonify(error="Upload the book PDF first."), 400
    data = request.get_json(silent=True) or {}
    count = data.get("count") if isinstance(data.get("count"), int) else 3
    count = max(1, min(8, count))
    focus = str(data.get("focus") or "").strip()[:500]
    try:
        suggestions = suggest_from_book(text, count, focus, db.book_sections_used(conn()))
    except FormatError as e:
        return jsonify(error=str(e)), 502
    created = []
    for s in suggestions:
        raw = f"From the book: {s['section']}. {s['source_note']}".strip()
        created.append(db.create(conn(), raw, s["meditation"], source="book", source_section=s["section"]))
    return jsonify(created), 201


@app.patch("/admin/api/meditations/<int:mid>")
@admin_required
def api_update(mid):
    if db.get(conn(), mid) is None:
        abort(404)
    data = request.get_json(silent=True) or {}
    fields = {}
    if isinstance(data.get("title"), str) and data["title"].strip():
        fields["title"] = data["title"].strip()
    if isinstance(data.get("summary"), str):
        fields["summary"] = data["summary"].strip()
    if isinstance(data.get("duration_minutes"), int):
        fields["duration_minutes"] = max(1, min(60, data["duration_minutes"]))
    if isinstance(data.get("body"), list):
        body = [str(p).strip() for p in data["body"] if str(p).strip()]
        if body:
            fields["body"] = body
    m = db.update(conn(), mid, fields)
    # status: "draft" | "live" (now) | "scheduled" (needs publish_at, an ISO time with timezone)
    status = data.get("status")
    if status == "draft":
        m = db.set_draft(conn(), mid)
    elif status == "live":
        m = db.set_live(conn(), mid)
    elif status == "scheduled":
        try:
            at = db.to_utc_iso(str(data.get("publish_at") or ""))
        except ValueError:
            return jsonify(error="Pick a date and time to schedule it."), 400
        m = db.set_live(conn(), mid, at)
    return jsonify(m)


@app.delete("/admin/api/meditations/<int:mid>")
@admin_required
def api_delete(mid):
    db.delete(conn(), mid)
    return "", 204


if __name__ == "__main__":
    app.run(debug=True, port=8001)
