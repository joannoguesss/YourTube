"""Decide whether what the user typed is a YouTube link or a search."""

import re
from urllib.parse import parse_qs, urlsplit

VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
YOUTUBE_HOSTS = {"youtube.com", "youtube-nocookie.com", "youtu.be"}
PATH_PREFIXES = {"shorts", "live", "embed", "v", "e"}


class LinkError(ValueError):
    """The text is a link, but not one that points to a YouTube video."""


def parse_start(value: str) -> int:
    """Turn "90", "90s" or "1h2m3s" into seconds."""
    if value.isascii() and value.isdigit():
        return int(value)
    match = re.fullmatch(r"(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?", value, re.ASCII)
    if not match:
        return 0
    hours, minutes, seconds = (int(part or 0) for part in match.groups())
    return hours * 3600 + minutes * 60 + seconds


def parse_input(text: str) -> dict:
    text = text.strip()
    looks_like_link = re.match(r"https?://", text, re.I) or re.match(
        r"(?:[\w-]+\.)*(?:youtube\.com|youtube-nocookie\.com|youtu\.be)/", text, re.I
    )
    if not looks_like_link:
        return {"kind": "search", "query": text}

    try:
        parts = urlsplit(text if re.match(r"https?://", text, re.I) else f"https://{text}")
        host = re.sub(r"^(?:www|m|music)\.", "", (parts.hostname or "").lower())
    except ValueError:
        raise LinkError("That link is not valid.") from None
    if host not in YOUTUBE_HOSTS:
        raise LinkError("That is not a YouTube link.")

    query = parse_qs(parts.query)
    segments = [segment for segment in parts.path.split("/") if segment]
    candidate = ""
    if host == "youtu.be":
        candidate = segments[0] if segments else ""
    elif segments and segments[0] == "watch":
        candidate = query.get("v", [""])[0]
    elif len(segments) > 1 and segments[0] in PATH_PREFIXES:
        candidate = segments[1]
    if not VIDEO_ID.fullmatch(candidate):
        raise LinkError("That link does not point to a single YouTube video.")

    start = (query.get("t") or query.get("start") or [""])[0]
    if not start and parts.fragment.startswith("t="):
        start = parts.fragment[2:]
    return {"kind": "video", "id": candidate, "start": parse_start(start)}
