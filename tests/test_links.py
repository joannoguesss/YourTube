import unittest

from server.links import LinkError, parse_input

ID = "aqz-KE-bpKQ"


class LinkTests(unittest.TestCase):
    def test_video_links(self):
        for link, start in {
            f"https://www.youtube.com/watch?v={ID}": 0,
            f"https://www.youtube.com/watch?list=PL123&v={ID}&t=1m5s": 65,
            f"https://youtu.be/{ID}?si=abc&t=90": 90,
            f"youtu.be/{ID}": 0,
            f"m.youtube.com/watch?v={ID}": 0,
            f"https://music.youtube.com/watch?v={ID}": 0,
            f"https://youtube.com/shorts/{ID}": 0,
            f"https://www.youtube.com/live/{ID}?t=2h": 7200,
            f"https://www.youtube-nocookie.com/embed/{ID}?start=12": 12,
            f"  https://www.youtube.com/watch?v={ID}#t=30s ": 30,
        }.items():
            with self.subTest(link):
                self.assertEqual(parse_input(link), {"kind": "video", "id": ID, "start": start})

    def test_searches(self):
        for text in ("big buck bunny", "what is youtube.com", "ac/dc live"):
            self.assertEqual(parse_input(text), {"kind": "search", "query": text})

    def test_rejected_links(self):
        for link in (
            f"https://example.com/watch?v={ID}",
            f"https://youtube.com.evil.test/watch?v={ID}",
            "https://www.youtube.com/@Blender",
            "https://www.youtube.com/watch?v=short",
            "https://[broken",
        ):
            with self.subTest(link), self.assertRaises(LinkError):
                parse_input(link)
