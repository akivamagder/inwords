"""Turns a raw meditation idea into the site's meditation format using Claude."""
import json

import anthropic

MODEL = "claude-opus-5-5"

SYSTEM = """You turn rough meditation ideas into finished guided meditations for inwords, a quiet, \
literary website. Keep the author's idea, images and voice; don't add religious or clinical claims \
they didn't make. Write in plain, calm second person ("you"), short sentences, generous pauses. \
Return only the structured fields:
- title: 2-6 words, evocative, no quotes.
- summary: one sentence that tells a visitor what this meditation is about.
- duration_minutes: realistic length when read slowly with pauses (integer, 2-30).
- body: the meditation as a list of paragraphs, in order. Each paragraph is 1-4 sentences. \
Begin by settling the body and breath, develop the author's idea, and close by returning gently \
to the room. Use "(pause)" as its own paragraph where a long silence belongs."""

SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "summary": {"type": "string"},
        "duration_minutes": {"type": "integer"},
        "body": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["title", "summary", "duration_minutes", "body"],
    "additionalProperties": False,
}


BOOK_SYSTEM = """You are helping the author of a book create short guided meditations for inwords, \
their quiet, literary website. You'll get the full text of the book, with [Page N] markers. \
Find distinct passages that would make a good short meditation, and write one meditation for each. \
Stay faithful to the book's ideas, images and voice; don't invent claims it doesn't make. \
Each meditation is short (2-6 minutes read slowly), in calm second person, with short sentences. \
Begin by settling the body and breath, develop the passage's idea, and close by returning gently \
to the room. Use "(pause)" as its own paragraph where a long silence belongs.

For each meditation return:
- section: where in the book it comes from, as the reader would name it: chapter number and/or \
title, or a heading, plus the page range, e.g. "Chapter 3, The Open Hand (pp. 41-44)".
- source_note: one sentence on what in that passage the meditation draws from.
- title, summary (one sentence), duration_minutes (integer), body (list of paragraphs)."""

BOOK_SCHEMA = {
    "type": "object",
    "properties": {
        "meditations": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "section": {"type": "string"},
                    "source_note": {"type": "string"},
                    **SCHEMA["properties"],
                },
                "required": ["section", "source_note", *SCHEMA["required"]],
                "additionalProperties": False,
            },
        }
    },
    "required": ["meditations"],
    "additionalProperties": False,
}


class FormatError(Exception):
    pass


_client = None


def _get_client():
    global _client
    if _client is None:
        _client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY
    return _client


def _call(system, content, schema, max_tokens):
    try:
        with _get_client().beta.messages.stream(
            model=MODEL,
            max_tokens=max_tokens,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            output_config={
                "effort": "medium",
                "format": {"type": "json_schema", "schema": schema},
            },
            system=system,
            messages=[{"role": "user", "content": content}],
        ) as stream:
            response = stream.get_final_message()
    except anthropic.AuthenticationError as e:
        raise FormatError("The Claude API key on the server is missing or invalid.") from e
    except anthropic.RateLimitError as e:
        raise FormatError("Claude is rate limited right now. Try again in a minute.") from e
    except anthropic.APIStatusError as e:
        raise FormatError(f"Claude API error ({e.status_code}).") from e
    except anthropic.APIConnectionError as e:
        raise FormatError("Couldn't reach the Claude API.") from e

    if response.stop_reason == "refusal":
        raise FormatError("Claude declined to format this one. Try rewording the idea.")
    if response.stop_reason == "max_tokens":
        raise FormatError("The response was cut off. Try a shorter idea.")

    text = "".join(b.text for b in response.content if b.type == "text")
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        raise FormatError("Claude returned something unreadable. Try again.") from e


def _clean(data):
    body = [p.strip() for p in data.get("body", []) if str(p).strip()]
    if not data.get("title") or not body:
        raise FormatError("Claude returned an empty meditation. Try again.")
    return {
        "title": data["title"].strip(),
        "summary": data.get("summary", "").strip(),
        "duration_minutes": max(1, min(60, int(data.get("duration_minutes") or 5))),
        "body": body,
    }


def format_meditation(raw_idea: str) -> dict:
    return _clean(_call(SYSTEM, raw_idea, SCHEMA, 16000))


def suggest_from_book(book_text: str, count: int, focus: str = "", avoid_sections=()) -> list:
    """Returns [{"section", "source_note", "meditation": {...}}]."""
    ask = f"Suggest {count} short meditations, each from a different passage of the book."
    if focus:
        ask += f"\nFocus on: {focus}"
    if avoid_sections:
        ask += ("\nThese sections already have meditations, so choose other passages:\n- "
                + "\n- ".join(avoid_sections))
    content = [
        # The book is the same on every request, so cache it: repeat suggestions cost far less.
        {"type": "text", "text": "<book>\n" + book_text + "\n</book>",
         "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": ask},
    ]
    data = _call(BOOK_SYSTEM, content, BOOK_SCHEMA, 32000)
    out = []
    for item in data.get("meditations", [])[:count]:
        try:
            m = _clean(item)
        except FormatError:
            continue
        out.append({"section": item.get("section", "").strip(),
                    "source_note": item.get("source_note", "").strip(), "meditation": m})
    if not out:
        raise FormatError("Claude didn't return any usable meditations. Try again.")
    return out
