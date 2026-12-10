"""Stores the uploaded book PDF as page-numbered text, for Claude to draw meditations from."""
import io
import json
import os

from pypdf import PdfReader

BOOK_DIR = os.path.dirname(os.environ.get("INWORDS_DB", "/var/lib/inwords/meditations.db")) or "."
TEXT_PATH = os.path.join(BOOK_DIR, "book.txt")
META_PATH = os.path.join(BOOK_DIR, "book.json")


class BookError(Exception):
    pass


def save_pdf(filename, data, uploaded_at):
    try:
        reader = PdfReader(io.BytesIO(data))
        pages = [(p.extract_text() or "").strip() for p in reader.pages]
    except Exception as e:  # pypdf raises many types on damaged files
        raise BookError("Couldn't read that PDF. Is it a valid, unlocked PDF file?") from e
    words = sum(len(p.split()) for p in pages)
    if words < 200:
        raise BookError("That PDF has almost no selectable text (it may be scanned images). "
                        "Export it with text, or run OCR on it first.")
    text = "\n\n".join(f"[Page {i}]\n{p}" for i, p in enumerate(pages, 1) if p)
    os.makedirs(BOOK_DIR, exist_ok=True)
    with open(TEXT_PATH, "w", encoding="utf-8") as f:
        f.write(text)
    meta = {"filename": filename, "pages": len(pages), "words": words, "uploaded_at": uploaded_at}
    with open(META_PATH, "w", encoding="utf-8") as f:
        json.dump(meta, f)
    return meta


def info():
    try:
        with open(META_PATH, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return None


def text():
    try:
        with open(TEXT_PATH, encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        return None
