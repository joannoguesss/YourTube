"""Build HLS playlists from the segment index inside YouTube's fragmented MP4 files.

YouTube's MP4 streams already contain independent fragments and a table ("sidx")
with their sizes and durations. HLS can point at those fragments as they are, so
nothing has to be downloaded in full, converted or written to disk.
"""

import math
import struct
from dataclasses import dataclass


class NeedMoreData(Exception):
    def __init__(self, size: int):
        super().__init__(f"{size} bytes needed")
        self.size = size


@dataclass(frozen=True)
class Segment:
    start: int
    end: int  # inclusive, as in an HTTP Range header
    duration: float


@dataclass(frozen=True)
class SegmentIndex:
    init_end: int  # inclusive
    segments: tuple[Segment, ...]


def parse_index(data: bytes) -> SegmentIndex:
    offset = 0
    while True:
        if offset + 8 > len(data):
            raise NeedMoreData(offset + 4096)
        size, kind = struct.unpack_from(">I4s", data, offset)
        if size < 8:
            raise ValueError("Unsupported MP4 box size")
        if kind in (b"moof", b"mdat"):
            raise ValueError("The stream has no segment index")
        if kind == b"sidx":
            if offset + size > len(data):
                raise NeedMoreData(offset + size)
            return _parse_sidx(data[offset : offset + size], offset)
        offset += size


def _parse_sidx(box: bytes, box_offset: int) -> SegmentIndex:
    version = box[8]
    timescale = struct.unpack_from(">I", box, 16)[0]
    if version == 0:
        first_offset = struct.unpack_from(">I", box, 24)[0]
        position = 28
    else:
        first_offset = struct.unpack_from(">Q", box, 28)[0]
        position = 36
    count = struct.unpack_from(">H", box, position + 2)[0]
    position += 4

    start = box_offset + len(box) + first_offset
    segments = []
    for _ in range(count):
        reference, duration, _sap = struct.unpack_from(">III", box, position)
        position += 12
        if reference >> 31:
            raise ValueError("Nested segment indexes are not supported")
        segments.append(Segment(start, start + reference - 1, duration / timescale))
        start += reference
    if not segments:
        raise ValueError("The segment index is empty")
    return SegmentIndex(init_end=box_offset - 1, segments=tuple(segments))


def media_playlist(index: SegmentIndex, itag: str) -> str:
    target = math.ceil(max(segment.duration for segment in index.segments))
    lines = [
        "#EXTM3U",
        "#EXT-X-VERSION:7",
        f"#EXT-X-TARGETDURATION:{target}",
        "#EXT-X-MEDIA-SEQUENCE:0",
        "#EXT-X-PLAYLIST-TYPE:VOD",
        "#EXT-X-INDEPENDENT-SEGMENTS",
        f'#EXT-X-MAP:URI="{itag}/init.mp4"',
    ]
    for number, segment in enumerate(index.segments):
        lines += [f"#EXTINF:{segment.duration:.6f},", f"{itag}/{number}.m4s"]
    lines.append("#EXT-X-ENDLIST")
    return "\n".join(lines) + "\n"


def master_playlist(videos: list, audio) -> str:
    lines = [
        "#EXTM3U",
        "#EXT-X-VERSION:7",
        "#EXT-X-INDEPENDENT-SEGMENTS",
        '#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="audio",NAME="Original",DEFAULT=YES,'
        f'AUTOSELECT=YES,CHANNELS="2",URI="{audio.itag}.m3u8"',
    ]
    for video in videos:
        average = int((video.bitrate + audio.bitrate) * 1000)
        lines.append(
            f"#EXT-X-STREAM-INF:BANDWIDTH={int(average * 1.5)},AVERAGE-BANDWIDTH={average},"
            f'CODECS="{video.codec},{audio.codec}",RESOLUTION={video.width}x{video.height},'
            f'FRAME-RATE={video.fps:.3f},AUDIO="audio"'
        )
        lines.append(f"{video.itag}.m3u8")
    return "\n".join(lines) + "\n"
