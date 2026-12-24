import asyncio
import time
import unittest

import httpx

from server.media import Media, MemoryCache, VideoGate
from server.youtube import Catalog, Format, Video, YouTubeError, choose_formats
from tests.test_hls import FTYP, sidx

FILE = FTYP + sidx(0, [(100, 5000), (50, 2500)]) + bytes(range(150))


def make_video(video_id, url, loaded_at=0.0, available_at=0.0):
    audio = Format("140", url, {}, "mp4a.40.2", 128, available_at=available_at)
    return Video(video_id, {}, [], audio, time.time() + 1000, loaded_at)


def serve_range(request):
    start, end = map(int, request.headers["range"].removeprefix("bytes=").split("-"))
    return httpx.Response(206, content=FILE[start : end + 1])


class MediaTests(unittest.IsolatedAsyncioTestCase):
    async def test_requests_are_shared_and_cached(self):
        calls = []

        def handler(request):
            calls.append(request.headers["range"])
            return serve_range(request)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            media = Media(Catalog(lambda video_id: make_video(video_id, "https://media.test/a")), client)
            first = await asyncio.gather(*(media.segment("v", "140", 1) for _ in range(5)))
            again = await media.segment("v", "140", 1)
        self.assertEqual({*first, again}, {bytes(range(100, 150))})
        self.assertEqual(len(calls), 2)  # index and segment

    async def test_expired_url_is_replaced(self):
        loads = []

        def loader(video_id):
            loads.append(video_id)
            return make_video(video_id, f"https://media.test/{len(loads)}")

        def handler(request):
            return httpx.Response(403) if request.url.path == "/1" else serve_range(request)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            data = await Media(Catalog(loader), client).segment("v", "140", 0)
        self.assertEqual((data, len(loads)), (bytes(range(100)), 2))

    async def test_constant_rejection_does_not_flood_youtube(self):
        loads = []

        def loader(video_id):
            loads.append(video_id)
            return make_video(video_id, "https://media.test/a", time.time())

        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(403))) as client:
            media = Media(Catalog(loader), client)
            for _ in range(5):
                with self.assertRaises(YouTubeError):
                    await media.segment("v", "140", 0)
        self.assertEqual(len(loads), 1)

    async def test_waits_until_a_new_url_works(self):
        ready = time.time() + 0.5
        loads = []

        def loader(video_id):
            loads.append(video_id)
            return make_video(video_id, "https://media.test/a", time.time(), ready)

        def handler(request):
            return httpx.Response(403) if time.time() < ready else serve_range(request)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            data = await Media(Catalog(loader), client).segment("v", "140", 0)
        self.assertEqual((data, len(loads)), (bytes(range(100)), 1))

    async def test_only_two_videos_at_once(self):
        gate, active, peak = VideoGate(2), set(), []

        async def use(video_id):
            async with gate.slot(video_id):
                active.add(video_id)
                peak.append(len(active))
                await asyncio.sleep(0.01)
                active.discard(video_id)

        await asyncio.gather(*(use(str(number)) for number in range(6)))
        self.assertEqual((max(peak), len(peak)), (2, 6))

    def test_cache_stays_under_its_limit(self):
        cache = MemoryCache(limit=100)
        for number in range(10):
            cache.put((number,), b"x" * 30)
        self.assertEqual((cache.size, cache.get((0,)), len(cache.get((9,)))), (90, None, 30))


class FormatTests(unittest.TestCase):
    def test_choice(self):
        def raw(itag, **values):
            return {"format_id": itag, "protocol": "https", "url": "https://media.test", **values}

        def picture(itag, width, height, codec="avc1.64002A", fps=30):
            return raw(itag, vcodec=codec, acodec="none", width=width, height=height, fps=fps)

        def sound(itag, **values):
            return raw(itag, vcodec="none", **{"acodec": "mp4a.40.2", "audio_channels": 2, "tbr": 129, **values})

        videos, audio = choose_formats(
            [
                picture("137", 1920, 1080),
                picture("299", 1920, 1080, fps=60),
                picture("vertical", 720, 1280),
                picture("264", 2560, 1440),
                picture("399", 1920, 1080, codec="av01.0.09M.08"),
                sound("140-dub", language_preference=-1),
                sound("140-original", language_preference=10),
                sound("140-drc", language_preference=10),
                sound("258", language_preference=10, audio_channels=6, tbr=388),
            ]
        )
        self.assertEqual([v.itag for v in videos], ["vertical", "299"])
        self.assertEqual(audio.itag, "140-original")
