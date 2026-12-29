"""How long a recording is, read from its own container (#1797).

A provider bills transcription by the second of audio, and dictation on a hosted
page or a widget is sent by a stranger. A byte cap does not bound seconds: Opus
at the lowest bitrate a script can ask for packs one to three hours into the
bytes 300 seconds of the composer's own recording take. So the length is read
here, before the provider is called, and the dictation core refuses a recording
longer than the organization allows.

**Read, not decoded.** Every container the composer records states its own
length or its timestamps somewhere cheap to reach, so nothing here knows a codec
and nothing new is installed:

- **WAV** - the PCM format's frame size and rate, against the size of the
  `data` chunk. A frame size its channels and sample width do not make is
  unknown.
- **Ogg** (Opus or Vorbis) - each logical stream's furthest granule position,
  less Opus's pre-skip, at the rate its first page declares, added up: a chained
  file plays its streams one after another. Every page's checksum is verified,
  as a decoder does before it reads one.
- **WebM / Matroska** - the larger of the segment's `Duration`, when the muxer
  wrote one, and the latest block timestamp. `MediaRecorder` writes no
  `Duration`, so for a browser recording it is the cluster timecode plus the
  last block's offset, scaled by `TimecodeScale`.
- **MP4 / M4A** - the largest of the movie header's duration, each track's
  sample durations added up, the fragment duration the movie extends to, and
  where each track's last fragment ends, in that track's timescale. Safari's
  `MediaRecorder` writes a fragmented file whose movie header says 0, so the
  fragments are what carry its length.
- **MP3** - every frame's samples at its own rate, walked header to header past
  an ID3v2 tag. A Mattermost voice note is MP3, and the platform states no length
  for it (Codex on #2204). Anything after the last frame longer than a trailing
  tag is an unknown length: a decoder resynchronises past junk, so audio behind
  it would be heard and not counted.

**The container is sniffed, not taken from the declared type.** The type a
caller sends is a claim; the bytes are what a provider decodes. An unrecognised
container is an unknown length.

**A figure or `None`, never an exception, and never unbounded.** Every loop
advances through the bytes or spends from `MAX_ELEMENTS`, so a hostile file of
a million empty boxes costs a bounded amount of work, and anything malformed,
truncated in a header or out of budget answers `None`. What an unknown length
is worth is the caller's decision.

**The container's word, not the decoder's.** Where a container states its
length twice, the larger figure is taken, and a figure a decoder would not read
(an Ogg page whose checksum fails, a WAV frame size its format does not make)
is an unknown length. But a file built by hand to state less than it holds,
consistently, is measured at what it states. The byte cap the caller keeps is
what bounds that one.
"""

import math
import struct
import zlib
from collections.abc import Iterator
from dataclasses import dataclass

MAX_ELEMENTS = 100_000
"""How many chunks, pages, elements, boxes or samples one measurement may visit.

Ten minutes of browser Opus in WebM is 30,000 blocks at 20 ms each, and Safari's
AAC in MP4 under 30,000 samples, so an honest recording never comes near it. A
file that does is answered as unknown rather than walked to its end.
"""

_PCM_FORMATS = frozenset({0x0001, 0x0003, 0xFFFE})
"""WAV format tags whose frames are fixed-size: integer PCM, float, and
`WAVE_FORMAT_EXTENSIBLE`. A compressed format inside RIFF has no length a
header states, and is unknown."""

_OGG_HEADER = 27
_OGG_BEGINS = 0x02
"""The header-type flag on the first page of a logical stream."""

_OGG_CHECKSUM = slice(22, 26)
"""Where a page header keeps its CRC, which is computed with those bytes zeroed."""

_BIT_REVERSED = bytes(int(f"{byte:08b}"[::-1], 2) for byte in range(256))
"""Each byte with its bits in the opposite order, for `_ogg_checksum`."""

_OPUS_RATE = 48_000
"""Opus granule positions count 48 kHz samples whatever the input rate was."""

_EBML_HEADER = b"\x1a\x45\xdf\xa3"
_SEGMENT = 0x18538067
_CLUSTER = 0x1F43B675
_BLOCK_GROUP = 0xA0
_INFO = 0x1549A966
_TIMECODE_SCALE = 0x2AD7B1
_DURATION = 0x4489
_TIMECODE = 0xE7
_BLOCK = 0xA1
_SIMPLE_BLOCK = 0xA3
_DESCEND = frozenset({_SEGMENT, _CLUSTER, _BLOCK_GROUP})
"""Matroska elements walked into rather than over. `MediaRecorder` writes the
segment and each cluster with an unknown size, so their children are simply
what follows."""

_MP3_BITRATES = {
    (1, 3): (0, 32, 64, 96, 128, 160, 192, 224, 256, 288, 320, 352, 384, 416, 448),
    (1, 2): (0, 32, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 384),
    (1, 1): (0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320),
    (2, 3): (0, 32, 48, 56, 64, 80, 96, 112, 128, 144, 160, 176, 192, 224, 256),
    (2, 2): (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160),
    (2, 1): (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160),
}
"""kbit/s by (MPEG-1 or 2/2.5, layer bits) and the header's bitrate index; 0 is free format."""

_MP3_RATES = {3: (44_100, 48_000, 32_000), 2: (22_050, 24_000, 16_000), 0: (11_025, 12_000, 8_000)}
"""Sample rates by the header's version bits: MPEG-1, MPEG-2 and MPEG-2.5."""

_MP3_TRAILER = 4096
"""What may follow the last frame and still be a tag (ID3v1 is 128 bytes, an APE
tag a few hundred) rather than audio a decoder would find by resynchronising."""

_TRACK_RUN = b"trun"  # codespell:ignore trun
"""ISO-BMFF's track fragment run box, which lists a fragment's samples."""

_NANOSECONDS = 1_000_000_000
_DEFAULT_TIMECODE_SCALE = 1_000_000
"""Matroska's default tick: one millisecond, in nanoseconds."""

_MAX_UINT_BYTES = 8
"""An EBML unsigned integer is at most eight bytes. A wider one is no encoder's, and
read whole it would be a number of any size, slow to multiply and past a float."""


class _Malformed(ValueError):
    """A header that cannot be what it claims to be."""


class _Budget:
    """What is left of `MAX_ELEMENTS` for one measurement."""

    def __init__(self) -> None:
        self.left = MAX_ELEMENTS

    def spend(self, count: int = 1) -> None:
        self.left -= count
        if self.left < 0:
            raise _Malformed("out of budget")


def measure(content: bytes) -> float | None:
    """The recording's length in seconds, or `None` where it cannot be read.

    `None` covers a container this does not know, a header that is malformed or
    truncated, a file that would take more than `MAX_ELEMENTS` steps to read, and
    a figure that is not a finite, non-negative number.
    """
    if content.startswith(b"RIFF") and content[8:12] == b"WAVE":
        reader = _wav
    elif content.startswith(b"OggS"):
        reader = _ogg
    elif content.startswith(_EBML_HEADER):
        reader = _matroska
    elif content[4:8] == b"ftyp":
        reader = _mp4
    elif content.startswith(b"ID3") or _mp3_sync(content, 0):
        reader = _mp3
    else:
        return None
    try:
        seconds = reader(content, _Budget())
    except _Malformed, struct.error, IndexError, OverflowError:
        return None
    if seconds is None or not math.isfinite(seconds) or seconds < 0:
        return None
    return seconds


def _mp3_sync(content: bytes, position: int) -> bool:
    return (
        position + 4 <= len(content)
        and content[position] == 0xFF
        and content[position + 1] & 0xE0 == 0xE0
    )


def _mp3(content: bytes, budget: _Budget) -> float | None:
    """Every frame's samples at its own rate, from the first frame to the last.

    Walked rather than estimated from one frame's bitrate or a Xing header: a
    file whose first frame claims 320 kbit/s and whose others carry 8 would be
    measured at a fortieth of its length.
    """
    position = 0
    if content.startswith(b"ID3"):
        if len(content) < 10:
            raise _Malformed("truncated ID3 tag")
        size = 0
        for byte in content[6:10]:
            size = (size << 7) | (byte & 0x7F)
        footer = 10 if content[5] & 0x10 else 0
        position = 10 + size + footer
    seconds = 0.0
    frames = 0
    while _mp3_sync(content, position):
        budget.spend()
        version = (content[position + 1] >> 3) & 0x3
        layer = (content[position + 1] >> 1) & 0x3
        bitrate_index = content[position + 2] >> 4
        rate_index = (content[position + 2] >> 2) & 0x3
        padding = (content[position + 2] >> 1) & 0x1
        if version == 1 or layer == 0 or bitrate_index in (0, 15) or rate_index == 3:
            raise _Malformed("not an MP3 frame header")
        bitrate = _MP3_BITRATES[(1 if version == 3 else 2, layer)][bitrate_index] * 1000
        rate = _MP3_RATES[version][rate_index]
        if layer == 3:  # Layer I
            samples, length = 384, (12 * bitrate // rate + padding) * 4
        elif layer == 2 or version == 3:  # Layer II, or Layer III of MPEG-1
            samples, length = 1152, 144 * bitrate // rate + padding
        else:  # Layer III of MPEG-2 and 2.5
            samples, length = 576, 72 * bitrate // rate + padding
        seconds += samples / rate
        frames += 1
        position += length
    if frames == 0 or len(content) - position > _MP3_TRAILER:
        return None
    return seconds


def _wav(content: bytes, budget: _Budget) -> float | None:
    """The `data` chunk's frames at the rate the `fmt ` chunk declares.

    Frames rather than the header's `byte_rate`: for PCM the two agree, and
    where a file makes them disagree the frame size and rate are what a decoder
    plays it at. The frame size is held to what the channels and the sample
    width make, which is what a decoder reads the samples by: a frame stated
    larger would have the data measured at a fraction of what it plays for. A
    `data` chunk declared longer than the file - a streaming writer's
    placeholder - counts the bytes actually there.
    """
    position = 12
    bytes_per_second: int | None = None
    while position + 8 <= len(content):
        budget.spend()
        kind = content[position : position + 4]
        (size,) = struct.unpack_from("<I", content, position + 4)
        body = position + 8
        if kind == b"fmt ":
            if size < 16:
                raise _Malformed("fmt chunk too short")
            tag, channels, rate, _byte_rate, block_align, bits = struct.unpack_from(
                "<HHIIHH", content, body
            )
            if tag not in _PCM_FORMATS or rate == 0 or block_align == 0:
                return None
            if block_align != channels * ((bits + 7) // 8):
                return None
            bytes_per_second = rate * block_align
        elif kind == b"data":
            if bytes_per_second is None:
                return None
            return min(size, len(content) - body) / bytes_per_second
        # Chunks are padded to an even length.
        position = body + size + (size & 1)
    return None


def _ogg(content: bytes, budget: _Budget) -> float | None:
    """Every logical stream's furthest granule position, less Opus's pre-skip, at the
    rate its first page declares - added up.

    A decoder plays a chained file's streams one after another - two recordings
    joined end to end are one - so each stream counts. Overlapping streams would
    play together, and adding them is then an upper bound. A stream starts on the
    first page of its serial, or on one flagged as a beginning (a stream begun
    again under a serial already used): that page carries the codec's
    identification header, `OpusHead`, whose granules are always 48 kHz and whose
    pre-skip is priming the decoder drops, or Vorbis's, which states its own rate.
    Any other codec, or a stream with no granule set (`-1` marks a page on which no
    packet ends), is an unknown length.

    The pages are walked from the start, one budget step each, and each whole
    page's checksum is verified before anything on it is read. A decoder drops a
    page whose checksum fails and resynchronises to the next capture pattern,
    which may be inside the page it dropped. Stepping over such a page by its
    lacing would hide the pages within it from the count, and reading it would
    let a page no decoder plays declare a stream's rate or end, so it is an
    unknown length instead - as is a page of a version other than 0, which no
    decoder reads. A page cut short at the end cannot be checked and still counts
    its granule, which can only lengthen the figure. Bytes where a page should
    start, or a page that runs past the end, end the walk only if no capture
    pattern follows: a decoder resynchronises to the next one, so audio behind
    them would be heard and not counted.
    """
    ended = 0.0
    streams: dict[int, _OggStream] = {}
    position = 0
    resync = len(content)
    while position + _OGG_HEADER <= len(content):
        budget.spend()
        if not content.startswith(b"OggS", position):
            resync = position
            break
        if content[position + 4] != 0:
            raise _Malformed("an Ogg page of a version no decoder reads")
        body = position + _OGG_HEADER + content[position + 26]
        page_end = body + sum(content[position + _OGG_HEADER : body])
        if page_end <= len(content) and not _ogg_page_intact(content, position, page_end):
            raise _Malformed("an Ogg page whose checksum fails")
        granule, serial = struct.unpack_from("<qI", content, position + 6)
        stream = streams.get(serial)
        if stream is None or content[position + 5] & _OGG_BEGINS:
            if stream is not None:
                ended += stream.seconds()
            stream = streams[serial] = _OggStream.begun(content, body)
        stream.granule = max(stream.granule, granule)
        if page_end > len(content):
            resync = position + 4
            break
        position = page_end
    if not streams or content.find(b"OggS", resync) >= 0:
        return None
    return ended + sum(stream.seconds() for stream in streams.values())


def _ogg_page_intact(content: bytes, start: int, end: int) -> bool:
    """Whether the page between two offsets carries the CRC its bytes make."""
    page = content[start:end]
    (stated,) = struct.unpack_from("<I", page, _OGG_CHECKSUM.start)
    zeroed = page[: _OGG_CHECKSUM.start] + bytes(4) + page[_OGG_CHECKSUM.stop :]
    return _ogg_checksum(zeroed) == stated


def _ogg_checksum(page: bytes) -> int:
    """Ogg's CRC-32 of a page: polynomial 0x04C11DB7, most significant bit first,
    starting from 0 and not inverted at the end.

    Computed by `zlib`, whose CRC-32 is the same polynomial taken least significant
    bit first, from all ones and inverted: reversing the bits of every byte going in
    and of the result coming out turns one into the other, once zlib's starting
    value cancels its first inversion and an `^` its last. In C, a 25 MB recording
    is checked in tens of milliseconds, where a loop here would take seconds.
    """
    reflected = zlib.crc32(page.translate(_BIT_REVERSED), 0xFFFFFFFF) ^ 0xFFFFFFFF
    return int.from_bytes(reflected.to_bytes(4, "little").translate(_BIT_REVERSED), "big")


@dataclass
class _OggStream:
    """One logical stream of an Ogg file, as far as it has been walked."""

    rate: int
    pre_skip: int
    granule: int = -1

    @classmethod
    def begun(cls, content: bytes, payload: int) -> _OggStream:
        """The stream whose first page's packet starts at `payload`."""
        if content.startswith(b"OpusHead", payload):
            (pre_skip,) = struct.unpack_from("<H", content, payload + 10)
            return cls(_OPUS_RATE, pre_skip)
        if content.startswith(b"\x01vorbis", payload):
            (rate,) = struct.unpack_from("<I", content, payload + 12)
            if rate:
                return cls(rate, 0)
        raise _Malformed("not an Opus or Vorbis stream")

    def seconds(self) -> float:
        if self.granule < 0:
            raise _Malformed("no granule")
        return max(0, self.granule - self.pre_skip) / self.rate


def _matroska(content: bytes, budget: _Budget) -> float | None:
    """The larger of the stated `Duration` and the latest block, in seconds.

    One pass over the file: the segment, its clusters and their block groups are
    walked into, and everything else with a known size is stepped over. An
    element of unknown size that is not one of those cannot be stepped over,
    and the length is unknown.
    """
    scale = _DEFAULT_TIMECODE_SCALE
    stated: float | None = None
    cluster: int | None = None
    latest: int | None = None
    position = 0
    while position < len(content):
        budget.spend()
        element, position = _element_id(content, position)
        size, position = _element_size(content, position)
        if element in _DESCEND:
            continue
        if size is None:
            raise _Malformed("an element of unknown size that cannot be skipped")
        body, position = position, position + size
        if element == _INFO:
            scale, stated = _segment_info(content, body, min(position, len(content)), budget)
        elif element == _TIMECODE:
            if size > _MAX_UINT_BYTES:
                raise _Malformed("a cluster Timecode wider than an EBML integer")
            cluster = int.from_bytes(content[body:position], "big")
        elif element in (_SIMPLE_BLOCK, _BLOCK):
            if cluster is None:
                raise _Malformed("a block outside a cluster")
            _track, at = _element_size(content, body)
            (offset,) = struct.unpack_from(">h", content, at)
            latest = cluster + offset if latest is None else max(latest, cluster + offset)
    ticks = [figure for figure in (stated, latest) if figure is not None]
    if not ticks:
        return None
    return max(ticks) * scale / _NANOSECONDS


def _segment_info(
    content: bytes, start: int, end: int, budget: _Budget
) -> tuple[int, float | None]:
    """`(TimecodeScale, Duration)` from a segment's `Info`, defaulted where absent."""
    scale = _DEFAULT_TIMECODE_SCALE
    duration: float | None = None
    position = start
    while position < end:
        budget.spend()
        element, position = _element_id(content, position)
        size, position = _element_size(content, position)
        if size is None or position + size > end:
            raise _Malformed("an Info child past its parent")
        if element == _TIMECODE_SCALE:
            if size > _MAX_UINT_BYTES:
                raise _Malformed("a TimecodeScale wider than an EBML integer")
            scale = int.from_bytes(content[position : position + size], "big")
            if scale == 0:
                raise _Malformed("a zero TimecodeScale")
        elif element == _DURATION:
            if size not in (4, 8):
                raise _Malformed("a Duration that is not a float")
            (duration,) = struct.unpack_from(">f" if size == 4 else ">d", content, position)
        position += size
    return scale, duration


def _element_id(content: bytes, position: int) -> tuple[int, int]:
    """An EBML element id, marker bit kept as Matroska writes ids, and where it ends."""
    first = content[position]
    length = 9 - first.bit_length()
    if first == 0 or length > 4:
        raise _Malformed("an element id longer than four bytes")
    end = position + length
    if end > len(content):
        raise _Malformed("a truncated element id")
    return int.from_bytes(content[position:end], "big"), end


def _element_size(content: bytes, position: int) -> tuple[int | None, int]:
    """An EBML variable-length size, `None` when every value bit is set (unknown)."""
    first = content[position]
    if first == 0:
        raise _Malformed("a size longer than eight bytes")
    length = 9 - first.bit_length()
    end = position + length
    if end > len(content):
        raise _Malformed("a truncated size")
    value = int.from_bytes(content[position:end], "big") & ((1 << (7 * length)) - 1)
    return (None if value == (1 << (7 * length)) - 1 else value), end


def _mp4(content: bytes, budget: _Budget) -> float | None:
    """The longest of what the movie header, the tracks, `mehd` and the fragments say.

    The movie header's duration is in its own timescale. A track's own length is
    its sample table's durations added up: that is what a decoder times the
    samples by, so a movie header rewritten to say less does not shorten the
    recording. A fragment belongs to the track its `tfhd` names, and its samples
    are in that track's media timescale, defaulting to that track's `trex`; it
    starts at its `tfdt` decode time where it has one, else where that track's
    previous fragment ended, the first after the samples the movie itself holds.
    Each track's fragments are measured on their own timeline: divided by
    another track's timescale, a minute of audio would measure whatever that
    track's scale made of it. A track counts the later of where its fragments
    reach and all its samples played one after another, so fragments whose
    decode times step back over each other still count every sample.

    A second movie box, or a fragment naming a track the movie does not have, is
    an unknown length.
    """
    movie: _Movie | None = None
    ends: dict[int, int] = {}
    played: dict[int, int] = {}
    for kind, body, end in _boxes(content, 0, len(content), budget):
        if kind == b"moov":
            if movie is not None:
                raise _Malformed("a second movie box")
            movie = _movie(content, body, end, budget)
        elif kind == b"moof":
            if movie is None:
                raise _Malformed("a fragment before the movie that describes its tracks")
            for child, child_body, child_end in _boxes(content, body, end, budget):
                if child == b"traf":
                    track, base, ticks = _track_fragment(
                        content, child_body, child_end, budget, movie
                    )
                    before = movie.track_ticks[track]
                    reached = ends.setdefault(track, before)
                    ends[track] = max(reached, (reached if base is None else base) + ticks)
                    played[track] = played.get(track, before) + ticks
    if movie is None:
        return None
    figures = list(movie.seconds)
    for track, furthest in ends.items():
        if not movie.timescales[track]:
            raise _Malformed("fragments of a track with no timescale to count them in")
        figures.append(max(furthest, played[track]) / movie.timescales[track])
    return max(figures) if figures else None


@dataclass
class _Movie:
    """What an MP4's `moov` box says about its length."""

    seconds: list[float]
    """The movie header's duration, `mehd`'s, and each track's by its samples."""
    timescales: dict[int, int]
    """Each track's media timescale, by the track ID its `tkhd` states."""
    track_ticks: dict[int, int]
    """Each track's samples in the movie itself, in its timescale, by track ID."""
    default_durations: dict[int, int]
    """Each track's `trex` default sample duration, by track ID."""


def _movie(content: bytes, start: int, end: int, budget: _Budget) -> _Movie:
    """The movie header, every track and the fragment defaults of a `moov` box.

    A duration of all ones is the format's "unknown", and reads as 0 like an
    unset one. A track whose samples have durations but whose media header has
    no timescale cannot be measured, and neither can the file; nor can two tracks
    stating one ID, which would leave a fragment's timescale a choice.
    """
    movie_scale = duration = extends = 0
    seconds: list[float] = []
    timescales: dict[int, int] = {}
    track_ticks: dict[int, int] = {}
    default_durations: dict[int, int] = {}
    for kind, body, child_end in _boxes(content, start, end, budget):
        if kind == b"mvhd":
            movie_scale, duration = _timescale_and_duration(content, body)
        elif kind == b"trak":
            track, timescale, ticks = _track(content, body, child_end, budget)
            if ticks and not timescale:
                raise _Malformed("a track's samples with no timescale to count them in")
            if ticks:
                seconds.append(ticks / timescale)
            if track is not None:
                if track in timescales:
                    raise _Malformed("two tracks with one ID")
                timescales[track] = timescale
                track_ticks[track] = ticks
        elif kind == b"mvex":
            for child, child_body, _ in _boxes(content, body, child_end, budget):
                if child == b"mehd":
                    extends = _versioned(content, child_body, child_body + 4)
                elif child == b"trex":
                    track, _index, default = struct.unpack_from(">III", content, child_body + 4)
                    if track in default_durations:
                        raise _Malformed("two fragment defaults for one track")
                    default_durations[track] = default
    if movie_scale:
        seconds += [ticks / movie_scale for ticks in (duration, extends) if ticks]
    return _Movie(seconds, timescales, track_ticks, default_durations)


def _once(seen: set[bytes], kind: bytes, *, as_kind: bytes | None = None) -> None:
    """Refuse a second box of a kind a track holds one of.

    A decoder reads one; which one is its choice, and a decoy left for this to read
    instead - an empty `minf` after the real one, a short `stts` before it - would
    shorten the recording.
    """
    key = as_kind or kind
    if key in seen:
        raise _Malformed(f"a second {kind.decode('latin-1')} box in one track")
    seen.add(key)


def _track(content: bytes, start: int, end: int, budget: _Budget) -> tuple[int | None, int, int]:
    """`(track ID, media timescale, sample ticks)` of one `trak`.

    The ID is `tkhd`'s, `None` without one; the timescale is `mdia/mdhd`'s and the
    ticks are `mdia/minf/stbl`'s samples' durations added up in it, each 0 where
    the track has none.
    """
    seen: set[bytes] = set()
    track: int | None = None
    timescale = ticks = 0
    for kind, body, child_end in _boxes(content, start, end, budget):
        if kind == b"tkhd":
            _once(seen, kind)
            (track,) = struct.unpack_from(">I", content, body + (20 if content[body] == 1 else 12))
        elif kind == b"mdia":
            for child, child_body, grandchild_end in _boxes(content, body, child_end, budget):
                if child == b"mdhd":
                    _once(seen, child)
                    timescale = _timescale_and_duration(content, child_body)[0]
                elif child == b"minf":
                    _once(seen, child)
                    ticks = _sample_table_ticks(content, child_body, grandchild_end, budget)
    return track, timescale, ticks


def _sample_table_ticks(content: bytes, start: int, end: int, budget: _Budget) -> int:
    """The durations `stts` gives a media information box's samples, added up.

    The time-to-sample table has to time as many samples as the sample size table
    (`stsz`, or the compact `stz2`) sizes, which is how many a decoder reads: one
    that times fewer leaves samples it does not count, and the track is unknown.
    So is a sample table with no size table or two of either table, and a second
    sample table, whose tables are second ones of each.
    """
    seen: set[bytes] = set()
    ticks = 0
    for kind, body, child_end in _boxes(content, start, end, budget):
        if kind != b"stbl":
            continue
        timed = 0
        sized: int | None = None
        for child, child_body, table_end in _boxes(content, body, child_end, budget):
            if child == b"stts":
                _once(seen, child)
                timed, ticks = _time_to_sample(content, child_body, table_end, budget)
            elif child in (b"stsz", b"stz2"):
                _once(seen, child, as_kind=b"stsz")
                (sized,) = struct.unpack_from(">I", content, child_body + 8)
        if sized != timed:
            raise _Malformed(
                "a sample table with no size table, or timing other samples than it sizes"
            )
    return ticks


def _time_to_sample(content: bytes, start: int, end: int, budget: _Budget) -> tuple[int, int]:
    """`(samples, ticks)` an `stts` box times: each entry's count, and count times delta."""
    (entries,) = struct.unpack_from(">I", content, start + 4)
    if start + 8 + entries * 8 > end:
        raise _Malformed("a time-to-sample table with more entries than bytes")
    budget.spend(entries)
    samples = ticks = 0
    for index in range(entries):
        count, delta = struct.unpack_from(">II", content, start + 8 + index * 8)
        samples += count
        ticks += count * delta
    if samples and not ticks:
        raise _Malformed("a time-to-sample table whose samples take no time")
    return samples, ticks


def _timescale_and_duration(content: bytes, body: int) -> tuple[int, int]:
    """`mvhd` and `mdhd` share a layout: times, then the timescale, then the duration."""
    if content[body] == 1:
        timescale, duration = struct.unpack_from(">IQ", content, body + 20)
        unknown = (1 << 64) - 1
    else:
        timescale, duration = struct.unpack_from(">II", content, body + 12)
        unknown = (1 << 32) - 1
    return timescale, 0 if duration == unknown else duration


def _versioned(content: bytes, body: int, at: int) -> int:
    """A field that is 64-bit in a version-1 box and 32-bit in a version-0 one."""
    return struct.unpack_from(">Q" if content[body] == 1 else ">I", content, at)[0]


def _track_fragment(
    content: bytes, start: int, end: int, budget: _Budget, movie: _Movie
) -> tuple[int, int | None, int]:
    """`(track ID, tfdt decode time or None, sample ticks)` of one `traf`.

    The track is the one its `tfhd` names, which comes first; a fragment with
    none, naming a track the movie does not have, or with a second `tfhd` or
    `tfdt`, is an unknown length. The default sample duration is the `tfhd`'s,
    else the track's `trex`; a zero one is no default.
    """
    track: int | None = None
    default_duration: int | None = None
    base: int | None = None
    ticks = 0
    for kind, body, child_end in _boxes(content, start, end, budget):
        if kind == b"tfhd":
            if track is not None:
                raise _Malformed("a second track fragment header")
            flags = int.from_bytes(content[body + 1 : body + 4], "big")
            (track,) = struct.unpack_from(">I", content, body + 4)
            if track not in movie.timescales:
                raise _Malformed("a fragment of a track the movie does not have")
            default_duration = movie.default_durations.get(track) or None
            at = body + 8 + (8 if flags & 0x01 else 0) + (4 if flags & 0x02 else 0)
            if flags & 0x08:
                (default_duration,) = struct.unpack_from(">I", content, at)
                default_duration = default_duration or None
        elif track is None:
            raise _Malformed("a track fragment that does not start with its header")
        elif kind == b"tfdt":
            if base is not None:
                raise _Malformed("a second decode time in one track fragment")
            base = _versioned(content, body, body + 4)
        elif kind == _TRACK_RUN:
            ticks += _run_duration(content, body, child_end, budget, default_duration)
    if track is None:
        raise _Malformed("a track fragment with no header")
    return track, base, ticks


def _run_duration(
    content: bytes, start: int, end: int, budget: _Budget, default_duration: int | None
) -> int:
    """A track run's samples added up: each its own duration, or the default for all.

    Samples that take no time are no length anyone plays: a run of them, or one
    on a default nobody stated, is an unknown length.
    """
    flags = int.from_bytes(content[start + 1 : start + 4], "big")
    (count,) = struct.unpack_from(">I", content, start + 4)
    at = start + 8 + (4 if flags & 0x001 else 0) + (4 if flags & 0x004 else 0)
    if not count:
        return 0
    if not flags & 0x100:
        if default_duration is None:
            raise _Malformed("a track run on a default duration nothing states")
        return count * default_duration
    stride = 4 * bin(flags & 0xF00).count("1")
    if at + count * stride > end:
        raise _Malformed("a track run with more samples than bytes")
    budget.spend(count)
    total = sum(struct.unpack_from(">I", content, at + index * stride)[0] for index in range(count))
    if not total:
        raise _Malformed("a track run whose samples take no time")
    return total


def _boxes(
    content: bytes, start: int, end: int, budget: _Budget
) -> Iterator[tuple[bytes, int, int]]:
    """`(type, body start, body end)` for each ISO-BMFF box between two offsets.

    A size of 1 means a 64-bit size follows; 0 means the box runs to the end of
    its parent. A box claiming to end past its parent is cut at the parent.
    """
    position = start
    while position + 8 <= end:
        budget.spend()
        size, kind = struct.unpack_from(">I4s", content, position)
        header = 8
        if size == 1:
            (size,) = struct.unpack_from(">Q", content, position + 8)
            header = 16
        elif size == 0:
            size = end - position
        if size < header:
            raise _Malformed("a box smaller than its header")
        yield kind, position + header, min(position + size, end)
        position += size
