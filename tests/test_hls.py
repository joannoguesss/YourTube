import struct
import unittest

from server.hls import NeedMoreData, Segment, media_playlist, parse_index


def sidx(version, references, first_offset=0):
    times = struct.pack(">II" if version == 0 else ">QQ", 0, first_offset)
    body = struct.pack(">B3xII", version, 1, 1000) + times + struct.pack(">HH", 0, len(references))
    body += b"".join(struct.pack(">III", size, duration, 0x90000000) for size, duration in references)
    return struct.pack(">I4s", len(body) + 8, b"sidx") + body


FTYP = struct.pack(">I4s8x", 16, b"ftyp")


class IndexTests(unittest.TestCase):
    def test_both_versions(self):
        for version in (0, 1):
            box = sidx(version, [(100, 5000), (50, 2500)], first_offset=10)
            index = parse_index(FTYP + box)
            first = 16 + len(box) + 10
            self.assertEqual(index.init_end, 15)
            self.assertEqual(index.segments, (Segment(first, first + 99, 5.0), Segment(first + 100, first + 149, 2.5)))

    def test_asks_for_more_data(self):
        data = FTYP + sidx(0, [(100, 5000)] * 20)
        with self.assertRaises(NeedMoreData) as caught:
            parse_index(data[:60])
        self.assertEqual(caught.exception.size, len(data))

    def test_file_without_index(self):
        with self.assertRaises(ValueError):
            parse_index(FTYP + struct.pack(">I4s", 8, b"moof"))

    def test_playlist(self):
        text = media_playlist(parse_index(FTYP + sidx(0, [(100, 5100), (50, 2500)])), "137")
        self.assertIn("#EXT-X-TARGETDURATION:6", text)
        self.assertIn("#EXTINF:2.500000,\n137/1.m4s\n#EXT-X-ENDLIST", text)
