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


class FormatError(Exception):
    pass


_client = None


def _get_client():
    global _client
    if _client is None:
        _client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY
    return _client


def format_meditation(raw_idea: str) -> dict:
    try:
        response = _get_client().beta.messages.create(
            model=MODEL,
            max_tokens=16000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            output_config={
                "effort": "medium",
                "format": {"type": "json_schema", "schema": SCHEMA},
            },
            system=SYSTEM,
            messages=[{"role": "user", "content": raw_idea}],
        )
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
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise FormatError("Claude returned something unreadable. Try again.") from e

    body = [p.strip() for p in data.get("body", []) if str(p).strip()]
    if not data.get("title") or not body:
        raise FormatError("Claude returned an empty meditation. Try again.")
    return {
        "title": data["title"].strip(),
        "summary": data.get("summary", "").strip(),
        "duration_minutes": max(1, min(60, int(data.get("duration_minutes") or 5))),
        "body": body,
    }
