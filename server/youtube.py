"""Everything that talks to YouTube through yt-dlp. No account and no cookies."""

import asyncio
import logging
import re
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from itertools import islice
from urllib.parse import parse_qs, urlsplit

import yt_dlp

from .hls import SegmentIndex

log = logging.getLogger("yourtube")

MAX_VIDEO_SIDE = 1080
URL_SAFETY_MARGIN = 300
DEFAULT_URL_LIFETIME = 3 * 3600
MIN_REFRESH_INTERVAL = 30
MAX_CACHED_VIDEOS = 30
SEARCH_PAGE_SIZE = 24
SEARCH_LIFETIME = 600
MAX_CACHED_SEARCHES = 20

# Checked in order against yt-dlp's error text.
KNOWN_ERRORS = [
    (r"not a bot", "YouTube is limiting this connection for now. Wait a while and try again."),
    (r"confirm your age|age.restricted|inappropriate", "This video is age-restricted and needs an account."),
    (r"private video|video is private", "This video is private."),
    (r"members.only|join this channel", "This video is for channel members only."),
    (r"requires payment|purchase|\brent(al|ed)?\b", "This is a paid video."),
    (r"drm", "This video is DRM protected and cannot be played here."),
    (r"premieres? in|will begin in|live event", "This video has not started yet."),
    (r"\bcountry\b|\bregion\b|\bgeo", "This video is not available in your country."),
    (r"429|too many requests", "YouTube is limiting this connection for now. Wait a while and try again."),
    (r"unavailable|removed|terminated|not available|does not exist", "This video is not available."),
    (r"timed out|resolve|connection|network", "Could not reach YouTube. Check your internet connection."),
]


class YouTubeError(Exception):
    """An error whose text can be shown to the user."""


class _YtdlpLogger:
    def debug(self, message):
        pass

    def info(self, message):
        pass

    def warning(self, message):
        log.debug("yt-dlp: %s", message)

    def error(self, message):
        log.debug("yt-dlp: %s", message)


BASE_OPTIONS = {
    "quiet": True,
    "skip_download": True,
    "noplaylist": True,
    "socket_timeout": 15,
    "retries": 2,
    "logger": _YtdlpLogger(),
}


def friendly_error(error: Exception) -> YouTubeError:
    text = str(error)
    log.warning("yt-dlp failed: %s", text)
    for pattern, message in KNOWN_ERRORS:
        if re.search(pattern, text, re.I):
            return YouTubeError(message)
    return YouTubeError('YouTube did not return this. If it keeps happening, run "./yourtube update".')


@dataclass(frozen=True)
class Format:
    itag: str
    url: str
    headers: dict
    codec: str
    bitrate: float
    width: int = 0
    height: int = 0
    fps: float = 0
    available_at: float = 0  # YouTube may reject the URL until this moment


@dataclass
class Video:
    id: str
    details: dict
    videos: list[Format]
    audio: Format
    expires_at: float
    loaded_at: float = field(default_factory=time.time)
    indexes: dict[str, SegmentIndex] = field(default_factory=dict)

    def format(self, itag: str) -> Format | None:
        return next((f for f in [*self.videos, self.audio] if f.itag == itag), None)


def _to_format(raw: dict, codec: str) -> Format:
    return Format(
        itag=raw["format_id"],
        url=raw["url"],
        headers=dict(raw.get("http_headers") or {}),
        codec=codec,
        bitrate=raw.get("tbr") or 0,
        width=raw.get("width") or 0,
        height=raw.get("height") or 0,
        fps=raw.get("fps") or 30,
        available_at=raw.get("available_at") or 0,
    )


def choose_formats(formats: list[dict]) -> tuple[list[Format], Format]:
    """Pick H.264 up to 1080p, one per size, and stereo AAC in the original language."""
    direct = [f for f in formats if f.get("protocol") == "https" and f.get("url") and not f.get("has_drm")]

    best_by_size: dict[int, dict] = {}
    for raw in direct:
        if not (raw.get("vcodec") or "").startswith("avc1") or raw.get("acodec") != "none":
            continue
        # Use the short side so that vertical videos are measured fairly.
        side = min(raw.get("width") or 0, raw.get("height") or 0)
        if not 0 < side <= MAX_VIDEO_SIDE:
            continue
        rank = (raw.get("fps") or 0, raw.get("tbr") or 0)
        current = best_by_size.get(side)
        if current is None or rank > (current.get("fps") or 0, current.get("tbr") or 0):
            best_by_size[side] = raw

    audio = [
        raw
        for raw in direct
        if (raw.get("acodec") or "").startswith("mp4a")
        and raw.get("vcodec") == "none"
        and (raw.get("audio_channels") or 2) <= 2
    ]
    if not best_by_size or not audio:
        raise YouTubeError("This video has no format that can be played here.")
    best_audio = max(
        audio,
        key=lambda raw: (
            raw.get("language_preference") or -1,
            "drc" not in raw["format_id"],
            raw["acodec"] == "mp4a.40.2",
            raw.get("tbr") or 0,
        ),
    )
    videos = [_to_format(best_by_size[side], best_by_size[side]["vcodec"]) for side in sorted(best_by_size)]
    return videos, _to_format(best_audio, best_audio["acodec"])


def _load_video(video_id: str) -> Video:
    try:
        with yt_dlp.YoutubeDL(BASE_OPTIONS) as ydl:
            info = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=False)
    except yt_dlp.utils.YoutubeDLError as error:
        raise friendly_error(error) from None
    if info.get("live_status") in ("is_live", "is_upcoming", "post_live"):
        raise YouTubeError("Live streams are not supported. Try again once the stream has ended.")

    videos, audio = choose_formats(info.get("formats") or [])
    expires = [parse_qs(urlsplit(f.url).query).get("expire", [""])[0] for f in [*videos, audio]]
    known = [int(value) for value in expires if value.isdigit()]
    return Video(
        id=video_id,
        details={
            "id": video_id,
            "title": info.get("title") or "",
            "channel": info.get("channel") or info.get("uploader") or "",
            "duration": info.get("duration"),
            "views": info.get("view_count"),
            "date": info.get("upload_date"),
            "description": info.get("description") or "",
        },
        videos=videos,
        audio=audio,
        expires_at=(min(known) if known else time.time() + DEFAULT_URL_LIFETIME) - URL_SAFETY_MARGIN,
    )


class Catalog:
    """Keeps recently opened videos in memory so YouTube is asked only once for each."""

    def __init__(self, loader=_load_video):
        self._loader = loader
        self._videos: OrderedDict[str, Video] = OrderedDict()
        self._loading: dict[str, asyncio.Task] = {}

    async def get(self, video_id: str) -> Video:
        video = self._videos.get(video_id)
        if video and video.expires_at > time.time():
            self._videos.move_to_end(video_id)
            return video
        return await self._load(video_id)

    async def refresh(self, stale: Video) -> Video:
        """Get new URLs after YouTube rejected the ones in "stale"."""
        current = self._videos.get(stale.id)
        if current is not None and current is not stale:
            return current
        if time.time() - stale.loaded_at < MIN_REFRESH_INTERVAL:
            raise YouTubeError("YouTube refused to send this video. Try again in a minute.")
        return await self._load(stale.id)

    async def _load(self, video_id: str) -> Video:
        task = self._loading.get(video_id)
        if task is None:
            task = asyncio.create_task(self._load_and_store(video_id))
            self._loading[video_id] = task
            task.add_done_callback(lambda _: self._loading.pop(video_id, None))
        return await asyncio.shield(task)

    async def _load_and_store(self, video_id: str) -> Video:
        video = await asyncio.to_thread(self._loader, video_id)
        self._videos[video_id] = video
        self._videos.move_to_end(video_id)
        while len(self._videos) > MAX_CACHED_VIDEOS:
            self._videos.popitem(last=False)
        return video


class _SearchSession:
    """One search whose results are requested from YouTube only as they are needed."""

    def __init__(self, query: str):
        self.created_at = time.time()
        self._lock = threading.Lock()
        self._query = query
        self._ydl = None
        self._entries = None
        self._results: list[dict] = []
        self._seen: set[str] = set()
        self._finished = False

    def page(self, offset: int) -> dict:
        end = offset + SEARCH_PAGE_SIZE
        with self._lock:
            try:
                if self._entries is None:
                    self._ydl = yt_dlp.YoutubeDL({**BASE_OPTIONS, "extract_flat": True})
                    found = self._ydl.extract_info(f"ytsearchall:{self._query}", download=False, process=False)
                    self._entries = iter(found.get("entries") or [])
                while len(self._results) < end and not self._finished:
                    batch = list(islice(self._entries, end - len(self._results)))
                    self._finished = not batch
                    self._results += [self._summary(entry) for entry in batch if self._is_new_video(entry)]
            except yt_dlp.utils.YoutubeDLError as error:
                self._entries = None
                self._results.clear()
                self._seen.clear()
                raise friendly_error(error) from None
            return {
                "results": self._results[offset:end],
                "next": None if self._finished and len(self._results) <= end else end,
            }

    def _is_new_video(self, entry: dict) -> bool:
        video_id = (entry or {}).get("id") or ""
        if len(video_id) != 11 or video_id in self._seen:
            return False
        self._seen.add(video_id)
        return True

    @staticmethod
    def _summary(entry: dict) -> dict:
        return {
            "id": entry["id"],
            "title": entry.get("title") or "",
            "channel": entry.get("channel") or entry.get("uploader") or "",
            "duration": entry.get("duration"),
            "views": entry.get("view_count"),
            "live": entry.get("live_status") == "is_live",
            "thumbnail": f"https://i.ytimg.com/vi/{entry['id']}/hqdefault.jpg",
        }


class Search:
    def __init__(self):
        self._sessions: OrderedDict[str, _SearchSession] = OrderedDict()

    async def page(self, query: str, offset: int) -> dict:
        key = " ".join(query.lower().split())
        session = self._sessions.get(key)
        if session is None or (offset == 0 and time.time() - session.created_at > SEARCH_LIFETIME):
            session = self._sessions[key] = _SearchSession(query)
        self._sessions.move_to_end(key)
        while len(self._sessions) > MAX_CACHED_SEARCHES:
            self._sessions.popitem(last=False)
        return await asyncio.to_thread(session.page, offset)
