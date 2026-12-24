"""Fetch pieces of video from YouTube and keep the latest ones in memory only."""

import asyncio
import logging
import time
from collections import Counter, OrderedDict
from contextlib import asynccontextmanager

import httpx

from .hls import NeedMoreData, SegmentIndex, parse_index
from .youtube import Catalog, Format, Video, YouTubeError

log = logging.getLogger("yourtube")

CACHE_LIMIT_BYTES = 192 * 1024 * 1024
MAX_SIMULTANEOUS_VIDEOS = 2
INDEX_READ_BYTES = 32 * 1024
MAX_INDEX_BYTES = 4 * 1024 * 1024
ATTEMPTS = 3
# New URLs usually start working a bit before the announced time, sometimes a bit after.
EARLY_START = 1.5
LATE_START = 3
EARLY_RETRY_DELAY = 0.7
MAX_ACTIVATION_WAIT = 30


class MemoryCache:
    def __init__(self, limit: int = CACHE_LIMIT_BYTES):
        self.limit = limit
        self.size = 0
        self._items: OrderedDict[tuple, bytes] = OrderedDict()

    def get(self, key: tuple) -> bytes | None:
        if key in self._items:
            self._items.move_to_end(key)
        return self._items.get(key)

    def put(self, key: tuple, data: bytes) -> None:
        if key in self._items:
            self.size -= len(self._items.pop(key))
        self._items[key] = data
        self.size += len(data)
        while self.size > self.limit:
            _, removed = self._items.popitem(last=False)
            self.size -= len(removed)


class VideoGate:
    """Let only a few different videos use the connection to YouTube at the same time."""

    def __init__(self, limit: int = MAX_SIMULTANEOUS_VIDEOS):
        self._limit = limit
        self._active: Counter[str] = Counter()
        self._changed = asyncio.Condition()

    @asynccontextmanager
    async def slot(self, video_id: str):
        async with self._changed:
            await self._changed.wait_for(lambda: video_id in self._active or len(self._active) < self._limit)
            self._active[video_id] += 1
        try:
            yield
        finally:
            async with self._changed:
                self._active[video_id] -= 1
                if not self._active[video_id]:
                    del self._active[video_id]
                self._changed.notify_all()


class Media:
    def __init__(self, catalog: Catalog, client: httpx.AsyncClient):
        self._catalog = catalog
        self._client = client
        self._cache = MemoryCache()
        self._gate = VideoGate()
        self._pending: dict[tuple, asyncio.Task] = {}

    async def index(self, video_id: str, itag: str) -> SegmentIndex:
        video, _ = await self._lookup(video_id, itag)
        if itag not in video.indexes:
            video.indexes[itag] = await self._shared(
                (video_id, itag, "index"), lambda: self._read_index(video_id, itag)
            )
        return video.indexes[itag]

    async def init(self, video_id: str, itag: str) -> bytes:
        index = await self.index(video_id, itag)
        return await self._piece(video_id, itag, "init", 0, index.init_end)

    async def segment(self, video_id: str, itag: str, number: int) -> bytes:
        index = await self.index(video_id, itag)
        if number >= len(index.segments):
            raise KeyError(number)
        segment = index.segments[number]
        return await self._piece(video_id, itag, number, segment.start, segment.end)

    async def _piece(self, video_id: str, itag: str, name, start: int, end: int) -> bytes:
        key = (video_id, itag, name)
        data = self._cache.get(key)
        if data is not None:
            return data

        async def load() -> bytes:
            loaded = await self._fetch(video_id, itag, start, end)
            if len(loaded) != end - start + 1:
                raise YouTubeError("YouTube sent an incomplete piece of the video.")
            self._cache.put(key, loaded)
            return loaded

        return await self._shared(key, load)

    async def _shared(self, key: tuple, load):
        """Run "load" once even when several requests want the same thing."""
        task = self._pending.get(key)
        if task is None:
            task = asyncio.create_task(load())
            self._pending[key] = task
            task.add_done_callback(lambda _: self._pending.pop(key, None))
        return await asyncio.shield(task)

    async def _read_index(self, video_id: str, itag: str) -> SegmentIndex:
        size = INDEX_READ_BYTES
        while size <= MAX_INDEX_BYTES:
            data = await self._fetch(video_id, itag, 0, size - 1)
            try:
                index = parse_index(data)
            except NeedMoreData as need:
                if need.size <= len(data) or len(data) < size:
                    break
                size = need.size
                continue
            except ValueError as error:
                log.warning("Unusable index in %s/%s: %s", video_id, itag, error)
                break
            self._cache.put((video_id, itag, "init"), data[: index.init_end + 1])
            return index
        raise YouTubeError("This video has no format that can be played here.")

    async def _lookup(self, video_id: str, itag: str) -> tuple[Video, Format]:
        video = await self._catalog.get(video_id)
        chosen = video.format(itag)
        if chosen is None:
            raise KeyError(itag)
        return video, chosen

    async def _fetch(self, video_id: str, itag: str, start: int, end: int) -> bytes:
        attempt = 0
        while attempt < ATTEMPTS:
            video, chosen = await self._lookup(video_id, itag)
            wait = chosen.available_at - EARLY_START - time.time()
            if wait > 0:
                await asyncio.sleep(min(wait, MAX_ACTIVATION_WAIT))
            headers = {**chosen.headers, "Range": f"bytes={start}-{end}", "Accept-Encoding": "identity"}
            status = None
            try:
                async with self._gate.slot(video_id):
                    response = await self._client.get(chosen.url, headers=headers)
                status = response.status_code
            except httpx.TransportError as error:
                log.warning("Network problem with %s: %s", video_id, type(error).__name__)
            if status == 206:
                return response.content
            if status == 403 and time.time() < chosen.available_at + LATE_START:
                await asyncio.sleep(EARLY_RETRY_DELAY)
                continue
            attempt += 1
            if status is not None:
                log.warning("YouTube answered %s for %s/%s", status, video_id, itag)
            if status in (403, 404, 410):
                await self._catalog.refresh(video)
            elif attempt < ATTEMPTS:
                await asyncio.sleep(0.25 * 2**attempt)
        raise YouTubeError("Could not get this part of the video from YouTube.")
