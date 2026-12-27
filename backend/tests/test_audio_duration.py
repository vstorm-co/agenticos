"""Reading a recording's length from its container, for the dictation cost ceiling (#1797).

The figure decides whether a stranger's recording reaches a paid provider, so
each container is read the way a browser writes it - and every malformed,
truncated or hostile shape has to come back as `None`, quickly, rather than
raise or walk a file to its end.
"""

import struct
import time

import pytest

from app.services.ml import audio_duration
from app.services.ml.audio_duration import measure
from tests.recordings import (
    OGG_BEGINS,
    TRACK_RUN,
    box,
    cluster,
    ebml,
    ftyp,
    full_box,
    header_box,
    id3,
    moof,
    mp3_frame,
    mvex,
    ogg_opus,
    ogg_page,
    opus_head,
    pcm_wav,
    segment_info,
    simple_block,
    stsz,
    stts,
    tfdt,
    tfhd,
    tkhd,
    track_run,
    trak,
    vorbis_id,
    wav,
    wav_chunk,
    wav_fmt,
    webm,
)


def test_an_unknown_container_has_no_length() -> None:
    assert measure(b"fLaC" + b"\x00" * 64) is None
    assert measure(b"") is None


# -- WAV ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("rate", "channels", "bits"),
    [(16_000, 1, 16), (8_000, 1, 8), (48_000, 2, 16), (48_000, 2, 24), (16_000, 1, 12)],
)
def test_a_wav_is_its_data_at_its_frame_rate(rate: int, channels: int, bits: int) -> None:
    assert measure(pcm_wav(1.5, rate=rate, channels=channels, bits=bits)) == pytest.approx(1.5)


def test_a_wav_steps_over_other_chunks_and_their_padding() -> None:
    recording = wav(
        wav_chunk(b"LIST", b"odd"),
        wav_fmt(tag=0xFFFE),
        wav_chunk(b"fact", b"\x00" * 4),
        wav_chunk(b"data", b"\x00" * 32_000),
    )

    assert measure(recording) == pytest.approx(1.0)


def test_a_streaming_writers_placeholder_size_counts_the_bytes_that_are_there() -> None:
    recording = wav(wav_fmt(), wav_chunk(b"data", b"\x00" * 64_000, declared=0xFFFFFFFF))

    assert measure(recording) == pytest.approx(2.0)


@pytest.mark.parametrize(
    "recording",
    [
        wav(wav_fmt(tag=0x0011), wav_chunk(b"data", b"\x00" * 100)),
        wav(wav_fmt(rate=0), wav_chunk(b"data", b"\x00" * 100)),
        wav(wav_fmt(bits=0), wav_chunk(b"data", b"\x00" * 100)),
        wav(wav_chunk(b"fmt ", b"\x01\x00" * 7), wav_chunk(b"data", b"\x00" * 100)),
        wav(wav_chunk(b"data", b"\x00" * 100), wav_fmt()),
        wav(wav_fmt()),
        wav(wav_fmt())[:30],
    ],
    ids=["compressed", "no-rate", "no-frame-size", "short-fmt", "data-first", "no-data", "cut"],
)
def test_a_wav_whose_length_a_header_does_not_state_is_unknown(recording: bytes) -> None:
    assert measure(recording) is None


@pytest.mark.parametrize(
    "fmt",
    [wav_fmt(block_align=4096), wav_fmt(block_align=1), wav_fmt(channels=2, block_align=2)],
    ids=["larger", "smaller", "a-channel-short"],
)
def test_a_frame_size_the_format_does_not_make_is_unknown(fmt: bytes) -> None:
    """A decoder reads PCM samples by their channels and width, not by the stated
    frame size: a minute stated in frames of 4096 bytes would measure 29 ms."""
    assert measure(wav(fmt, wav_chunk(b"data", b"\x00" * 64_000))) is None


# -- Ogg ----------------------------------------------------------------------


def test_an_opus_stream_is_its_last_granule_less_the_pre_skip() -> None:
    assert measure(ogg_opus(4.5)) == pytest.approx(4.5)


def test_a_vorbis_stream_counts_at_its_own_rate() -> None:
    recording = ogg_page(vorbis_id(rate=44_100), granule=0) + ogg_page(
        b"\x00" * 10, granule=88_200, sequence=1
    )

    assert measure(recording) == pytest.approx(2.0)


def test_the_last_page_is_found_past_pages_that_do_not_end_a_packet() -> None:
    """A trailing page with no packet ending on it (`-1`) and a page header cut
    short at the end of the file are stepped over: the length is the last granule
    a decoder would reach."""
    recording = ogg_opus(3.0) + ogg_page(b"\x00" * 10, granule=-1, sequence=3) + b"OggS\x00"

    assert measure(recording) == pytest.approx(3.0)


FFMPEG_OPUS = bytes.fromhex(
    "4f6767530002000000000000000000000000000000000228b57201134f707573486561640101380180bb00000000004f"
    "6767530000000000000000000000000000010000004995be54012e4f707573546167730600000066666d706567010000"
    "0014000000656e636f6465723d4c617663206c69626f7075734f6767530000c05d00000000000000000000020000007b"
    "9d6ccd1907060606060606060606060606060606060606060606060606080be63b23ab600808acb30ec60808acb30ec6"
    "0808acb30ec60808acb30ec60808acb30ec60808acb30ec60808acb30ec60808acb30ec60808acb30ec60808acb30ec6"
    "0808acb30ec60808acb30ec60808acb30ec60808acb30ec60808acb30ec60808acb30ec60808acb30ec60808acb30ec6"
    "0808acb30ec60808acb30ec60808acb30ec60808acb30ec60808acb30ec60808acb30ec64f676753000080bb00000000"
    "000000000000030000006fae8a9719060606060606060606060606060606060606060606060606060808acb30ec60808"
    "acb30ec60808acb30ec60808acb30ec60808acb30ec60808acb30ec60808acb30ec60808acb30ec60808acb30ec60808"
    "acb30ec60808acb30ec60808acb30ec60808acb30ec60808acb30ec60808acb30ec60808acb30ec60808acb30ec60808"
    "acb30ec60808acb30ec60808acb30ec60808acb30ec60808acb30ec60808acb30ec60808acb30ec60808acb30ec64f67"
    "675300004019010000000000000000000400000032d32cd6190606060606060606060606060606060606060606060606"
    "06060808acb30ec60808acb30ec60808acb30ec60808acb30ec60808acb30ec60808acb30ec60808acb30ec60808acb3"
    "0ec60808acb30ec60808acb30ec60808acb30ec60808acb30ec60808acb30ec60808acb30ec60808acb30ec60808acb3"
    "0ec60808acb30ec60808acb30ec60808acb30ec60808acb30ec60808acb30ec60808acb30ec60808acb30ec60808acb3"
    "0ec60808acb30ec64f6767530004781a0100000000000000000005000000da27a45601060808acb30ec6"
)
"""1.5 seconds of silence as ffmpeg writes it, `libopus` at 6 kbit/s in six pages
of half a second: the checksums are libogg's, not this suite's."""


def test_a_recording_ffmpeg_wrote_is_measured() -> None:
    assert measure(FFMPEG_OPUS) == pytest.approx(1.5)


def test_a_page_whose_packet_holds_the_capture_pattern_is_still_read() -> None:
    """Opus bytes can spell `OggS`. A page whose checksum holds is one a decoder
    reads whole, without resynchronising inside it, so it is measured."""
    recording = ogg_opus(3.0) + ogg_page(
        b"\x00" * 40 + ogg_page(b"\x00" * 10, granule=48_000), granule=48_000 * 8 + 312, sequence=3
    )

    assert measure(recording) == pytest.approx(8.0)


def _opus_headers() -> bytes:
    return ogg_page(opus_head(), granule=0, flags=OGG_BEGINS) + ogg_page(
        b"OpusTags", granule=0, sequence=1
    )


def _hidden_minute() -> bytes:
    return b"".join(
        ogg_page(b"\x00" * 300, granule=48_000 * second + 312, sequence=2 + second)
        for second in range(1, 61)
    )


@pytest.mark.parametrize(
    "recording",
    [
        _opus_headers()
        + ogg_page(_hidden_minute(), granule=48_000 + 312, sequence=2, bad_checksum=True),
        _opus_headers() + ogg_page(_hidden_minute(), granule=48_000 + 312, sequence=2, version=1),
        _opus_headers()
        + ogg_page(
            vorbis_id(rate=0xFFFFFFFF), granule=0, sequence=2, flags=OGG_BEGINS, bad_checksum=True
        )
        + _hidden_minute(),
        ogg_opus(3.0) + ogg_page(b"\x00" * 10, granule=48_000 * 900, sequence=3, version=1),
        ogg_opus(3.0)[:-1] + bytes([ogg_opus(3.0)[-1] ^ 1]),
    ],
    ids=[
        "pages-inside-one-whose-checksum-fails",
        "pages-inside-one-of-another-version",
        "a-rate-declared-on-a-page-whose-checksum-fails",
        "a-page-of-another-version",
        "a-flipped-payload-bit",
    ],
)
def test_a_page_a_decoder_would_drop_is_an_unknown_length(recording: bytes) -> None:
    """A decoder drops a page whose checksum fails, or of a version it does not
    read, and resynchronises to the next capture pattern - inside that page, if
    there is one. Stepped over, the page would hide a minute behind the second it
    states; read, a page no decoder plays would declare a rate that measures the
    minute after it at nothing."""
    assert measure(recording) is None


def test_every_page_of_a_long_recording_is_checked_in_time() -> None:
    """25 MB of the largest pages Ogg allows: the checksums are computed in C, so
    checking every one costs a fraction of the upload's own transfer."""
    page = ogg_page(b"\x00" * (255 * 255 - 1), granule=48_000 * 3_600 + 312, sequence=2)
    recording = _opus_headers() + page * (25_000_000 // len(page))

    started = time.perf_counter()
    assert measure(recording) == pytest.approx(3_600.0)
    assert time.perf_counter() - started < 1


def test_padding_with_no_page_behind_it_is_stepped_over() -> None:
    """Bytes with no capture pattern after them hold no page to resynchronise to."""
    assert measure(ogg_opus(3.0) + b"\x00" * 64) == pytest.approx(3.0)


def test_a_last_page_cut_short_still_counts_its_granule() -> None:
    """Its header is whole, so what it states is counted rather than guessed at."""
    recording = ogg_opus(3.0) + ogg_page(b"\x00" * 10, granule=48_000 * 900 + 312, sequence=3)[:-1]

    assert measure(recording) == pytest.approx(900.0)


@pytest.mark.parametrize(
    ("recording", "seconds"),
    [
        (ogg_opus(1.0, serial=7) + ogg_opus(10.0, serial=8), 11.0),
        (ogg_opus(10.0, serial=7) + ogg_opus(1.0, serial=8), 11.0),
        (
            ogg_opus(2.0, serial=7)
            + ogg_page(vorbis_id(rate=44_100), granule=0, serial=8, flags=OGG_BEGINS)
            + ogg_page(b"\x00" * 10, granule=88_200 * 3, serial=8, sequence=1)
            + ogg_opus(4.0, serial=9),
            12.0,
        ),
        # A stream begun again under the serial it ended with, as a cut-and-join can.
        (ogg_opus(600.0, serial=7) + ogg_opus(1.0, serial=7), 601.0),
    ],
    ids=["short-then-long", "long-then-short", "opus-vorbis-opus", "same-serial"],
)
def test_a_chained_ogg_is_every_stream_one_after_another(recording: bytes, seconds: float) -> None:
    """A decoder plays a chained file's streams in turn, so each is measured at its
    own rate and pre-skip and the lengths are added: the first stream alone would let
    a second's stream in front of ten minutes pass for a second."""
    assert measure(recording) == pytest.approx(seconds)


def test_a_stream_is_its_furthest_granule_not_its_last_one() -> None:
    """Granules only grow in a stream a muxer wrote; one that goes back is measured
    at the furthest it reached rather than at where it ended."""
    recording = ogg_opus(600.0) + ogg_page(b"\x00" * 10, granule=48_000, sequence=3)

    assert measure(recording) == pytest.approx(600.0)


def test_an_ogg_of_more_pages_than_the_budget_is_unknown() -> None:
    """Every page is visited, so a file of empty pages is bounded by `MAX_ELEMENTS`."""
    recording = ogg_opus(1.0) + b"".join(
        ogg_page(b"", granule=48_000 * 3_600, sequence=3 + index)
        for index in range(audio_duration.MAX_ELEMENTS)
    )

    started = time.perf_counter()
    assert measure(recording) is None
    assert time.perf_counter() - started < 2


def test_a_stream_shorter_than_its_pre_skip_is_no_length_rather_than_negative() -> None:
    recording = ogg_page(opus_head(pre_skip=312), granule=0) + ogg_page(b"\x00", granule=100)

    assert measure(recording) == 0


@pytest.mark.parametrize(
    "recording",
    [
        ogg_page(b"Speex   " + b"\x00" * 72, granule=0) + ogg_page(b"\x00", granule=48_000),
        ogg_page(vorbis_id(rate=0), granule=0) + ogg_page(b"\x00", granule=48_000),
        ogg_page(opus_head(), granule=-1) + ogg_page(b"\x00", granule=-1, sequence=1),
        b"OggS\x00\x02",
        ogg_opus(3.0) + ogg_page(b"\x00" * 10, granule=48_000 * 900, serial=99),
        ogg_opus(3.0) + b"\x00" * 64 + ogg_opus(600.0, serial=8),
        ogg_opus(3.0)
        + ogg_page(b"\x00" * 2_000, granule=48_000 * 3, sequence=3)[:35]
        + ogg_opus(600.0, serial=8),
        ogg_opus(3.0) + ogg_page(b"Speex   " + b"\x00" * 72, granule=0, serial=8),
    ],
    ids=[
        "unknown-codec",
        "no-rate",
        "no-granule",
        "cut",
        "a-stream-with-no-header",
        "junk-between-pages",
        "pages-inside-one-that-runs-past-the-end",
        "a-chained-stream-of-an-unknown-codec",
    ],
)
def test_an_ogg_stream_without_a_readable_end_is_unknown(recording: bytes) -> None:
    assert measure(recording) is None


# -- WebM ---------------------------------------------------------------------


def test_a_media_recorder_webm_is_its_last_cluster_and_block() -> None:
    """No `Duration`, and the segment and clusters of unknown size, as Chrome and
    Firefox stream them."""
    recording = webm(segment_info(), cluster(0, [0, 20, 980]), cluster(1000, [0, 20, 1960]))

    assert measure(recording) == pytest.approx(2.96)


def test_a_stated_duration_is_read_and_the_larger_figure_wins() -> None:
    stated = segment_info(duration=struct.pack(">d", 5000.0))
    short_stated = segment_info(duration=struct.pack(">f", 100.0))
    blocks = cluster(0, [0, 2500], unknown=False)

    assert measure(webm(stated, blocks)) == pytest.approx(5.0)
    assert measure(webm(short_stated, blocks)) == pytest.approx(2.5)
    assert measure(webm(stated)) == pytest.approx(5.0)


def test_a_timecode_scale_other_than_a_millisecond_is_applied() -> None:
    recording = webm(segment_info(scale=500_000), cluster(0, [4000]))

    assert measure(recording) == pytest.approx(2.0)


def test_a_block_inside_a_block_group_counts_too() -> None:
    group = ebml(0xA0, simple_block(3000, element=0xA1))
    recording = webm(ebml(0x1F43B675, ebml(0xE7, b"\x00") + group, unknown=True))

    assert measure(recording) == pytest.approx(3.0)


@pytest.mark.parametrize(
    "recording",
    [
        webm(segment_info()),
        webm(simple_block(10)),
        webm(ebml(0x1654AE6B, unknown=True)),
        webm(segment_info(scale=0)),
        webm(segment_info(duration=b"\x00\x01")),
        webm(segment_info(duration=struct.pack(">d", float("nan")))),
        webm(segment_info(duration=struct.pack(">d", -1.0))),
        webm(ebml(0x1549A966, ebml(0x4489, b"\x00" * 8)[:-4])),
        webm() + b"\x00",
        webm() + b"\x08\x81",
        webm() + b"\x1a\x45",
        webm() + b"\xec\x00",
        webm() + b"\xec\x40",
        webm(segment_info(), ebml(0x1F43B675, ebml(0xE7, b"\xff" * 9) + simple_block(10))),
        webm(ebml(0x1549A966, ebml(0x2AD7B1, b"\xff" * 9)), cluster(0, [10])),
    ],
    ids=[
        "nothing-timed",
        "block-outside-a-cluster",
        "unknown-size-elsewhere",
        "zero-scale",
        "duration-not-a-float",
        "duration-not-a-number",
        "duration-negative",
        "info-child-past-its-parent",
        "id-of-zero",
        "id-over-four-bytes",
        "id-cut",
        "size-of-zero",
        "size-cut",
        "timecode-wider-than-an-integer",
        "timecode-scale-wider-than-an-integer",
    ],
)
def test_a_webm_without_a_readable_length_is_unknown(recording: bytes) -> None:
    assert measure(recording) is None


# -- MP4 ----------------------------------------------------------------------


@pytest.mark.parametrize("version", [0, 1])
def test_an_mp4_is_its_movie_headers_duration(version: int) -> None:
    recording = ftyp() + box(
        b"moov", header_box(b"mvhd", 1000, 7229, version=version) + trak(44_100)
    )

    assert measure(recording) == pytest.approx(7.229)


@pytest.mark.parametrize("stated", [1000, 60_000, 0])
def test_an_mp4_is_at_least_its_tracks_sample_durations(stated: int) -> None:
    """A decoder times the samples by the sample table, so a movie header
    rewritten to say a second leaves the minute the samples play for."""
    samples = trak(44_100, timed=[(2583, 1024), (1, 1008)])
    recording = ftyp() + box(b"moov", header_box(b"mvhd", 1000, stated) + samples)

    assert measure(recording) == pytest.approx(max(stated / 1000, 60.0))


def test_every_track_is_measured_not_only_the_first() -> None:
    tracks = trak(1000, timed=[(10, 100)]) + trak(48_000, track_id=2, timed=[(1500, 960)])
    recording = ftyp() + box(b"moov", header_box(b"mvhd", 1000, 1000) + tracks)

    assert measure(recording) == pytest.approx(30.0)


def test_a_fragmented_mp4_is_where_its_last_fragment_ends() -> None:
    """Safari's `MediaRecorder` writes 0 in the movie header; the fragments say how
    long it is - each from its decode time, or after the previous one."""
    recording = (
        ftyp()
        + box(
            b"moov",
            header_box(b"mvhd", 1000, 0)
            + trak(48_000)
            + trak(1, track_id=2)
            + mvex(trex_duration=1024),
        )
        + moof(tfhd(), tfdt(0), track_run(47))
        + moof(tfhd(default_duration=2048, base_offset=True), track_run(10))
        + moof(tfhd(), box(b"sbgp"), tfdt(96_000, version=0), track_run(3, [1024, 1024, 960]))
        + box(b"mdat", b"\x00" * 16)
    )

    assert measure(recording) == pytest.approx((96_000 + 3008) / 48_000)


_MINUTE = [(2583, 1024), (1, 1008)]
"""A minute of 44.1 kHz AAC as its time-to-sample table times it."""


def _one_second_movie(*tracks: bytes) -> bytes:
    """A movie header saying one second, the tracks, and user data nothing reads."""
    movie = header_box(b"mvhd", 1000, 1000) + b"".join(tracks) + box(b"udta")
    return ftyp() + box(b"moov", movie)


def test_a_compact_sample_size_table_counts_like_a_full_one() -> None:
    track = trak(44_100, sample_table=stts(_MINUTE) + stsz(2584, compact=True))

    assert measure(_one_second_movie(track)) == pytest.approx(60.0)


def _media(*children: bytes) -> bytes:
    return box(b"trak", tkhd(1) + box(b"mdia", header_box(b"mdhd", 44_100, 0) + b"".join(children)))


def _table(*children: bytes) -> bytes:
    return box(b"stbl", box(b"stsd") + b"".join(children))


@pytest.mark.parametrize(
    "track",
    [
        trak(44_100, sample_table=stts([(43, 1024)]) + stsz(2584, compact=True)),
        trak(44_100, sample_table=stts([(43, 1024)])),
        trak(44_100, sample_table=stts(_MINUTE) + stsz(2584) + stsz(2584, compact=True)),
        trak(44_100, sample_table=stts([(43, 1024)]) + stts(_MINUTE) + stsz(2584)),
        _media(
            box(b"minf", _table(stts([(43, 1024)]), stsz(43)) + _table(stts(_MINUTE), stsz(2584)))
        ),
        trak(44_100, timed=_MINUTE, media_extra=box(b"minf")),
        trak(44_100, timed=_MINUTE, media_extra=header_box(b"mdhd", 0xFFFFFFF0, 0)),
        box(b"trak", tkhd(1) + tkhd(2) + box(b"mdia", header_box(b"mdhd", 44_100, 0))),
        box(
            b"trak",
            tkhd(1)
            + box(
                b"mdia",
                header_box(b"mdhd", 44_100, 0) + box(b"minf", _table(stts(_MINUTE), stsz(2584))),
            )
            + box(b"mdia", box(b"minf", _table(stts([(43, 1024)]), stsz(43)))),
        ),
    ],
    ids=[
        "compact-size-table-sizing-more-than-is-timed",
        "no-size-table",
        "two-size-tables",
        "two-time-to-sample-tables",
        "a-decoy-sample-table-first",
        "an-empty-media-information-box-last",
        "a-second-media-header",
        "a-second-track-header",
        "a-second-media-box",
    ],
)
def test_a_track_whose_boxes_a_decoder_could_read_otherwise_is_unknown(track: bytes) -> None:
    """A track holds one of each of these. Where it holds two, or the sample size
    table is missing, which one a decoder reads is its choice, and a decoy left for
    this to read instead would shorten a minute to a second."""
    assert measure(_one_second_movie(track)) is None


@pytest.mark.parametrize("header_version", [0, 1])
def test_a_fragment_is_counted_in_its_own_tracks_timescale(header_version: int) -> None:
    """Divided by the first track's timescale, a minute of audio in the second
    track's fragments would measure next to nothing."""
    recording = (
        ftyp()
        + box(
            b"moov",
            header_box(b"mvhd", 1000, 0)
            + trak(0xFFFFFFF0)
            + trak(48_000, track_id=2, header_version=header_version)
            + mvex(defaults={1: 1, 2: 960}),
        )
        + moof(tfhd(track_id=2), tfdt(0), track_run(3000))
    )

    assert measure(recording) == pytest.approx(60.0)


def test_each_track_continues_from_its_own_last_fragment() -> None:
    """Without a decode time, a fragment follows its own track's previous one,
    not whichever track's ended last."""
    recording = (
        ftyp()
        + box(
            b"moov",
            header_box(b"mvhd", 1000, 0)
            + trak(48_000)
            + trak(48_000, track_id=2)
            + mvex(defaults={1: 1024, 2: 1024}),
        )
        + moof(tfhd(), tfdt(0), track_run(100))
        + moof(tfhd(track_id=2), tfdt(0), track_run(10))
        + moof(tfhd(track_id=2), track_run(10))
    )

    assert measure(recording) == pytest.approx(100 * 1024 / 48_000)


def test_fragments_stepping_back_still_count_every_sample() -> None:
    """Three fragments each decoded from 0 reach only as far as one, but a decoder
    plays all three: the samples played one after another are the length."""
    recording = _fragmented(*(moof(tfhd(), tfdt(0), track_run(1000)) for _ in range(3)))

    assert measure(recording) == pytest.approx(3000 * 960 / 48_000)


def test_fragments_continue_after_the_samples_the_movie_holds() -> None:
    recording = _fragmented(moof(tfhd(), track_run(1500)), tracks=trak(48_000, timed=[(1500, 960)]))

    assert measure(recording) == pytest.approx(60.0)


def test_an_empty_run_needs_no_default_duration() -> None:
    recording = _fragmented(
        moof(tfhd(), tfdt(0), track_run(3000)),
        moof(tfhd(track_id=2), track_run(0)),
        tracks=trak(48_000) + trak(48_000, track_id=2),
        defaults=mvex(defaults={1: 960}),
    )

    assert measure(recording) == pytest.approx(60.0)


def _fragmented(
    *fragments: bytes, tracks: bytes | None = None, defaults: bytes | None = None
) -> bytes:
    movie = header_box(b"mvhd", 1000, 0) + (trak(48_000) if tracks is None else tracks)
    movie += mvex(trex_duration=960) if defaults is None else defaults
    return ftyp() + box(b"moov", movie) + b"".join(fragments)


_TREX = full_box(b"trex", struct.pack(">IIIII", 1, 1, 960, 0, 0))


@pytest.mark.parametrize(
    "recording",
    [
        _fragmented(moof(tfhd(track_id=9), tfdt(0), track_run(3000))),
        _fragmented(moof(tfhd(), track_run(3000)), tracks=trak(48_000) + trak(1)),
        _fragmented(moof(tfhd(), track_run(3000)), defaults=box(b"mvex", _TREX + _TREX)),
        _fragmented(moof(tfdt(0), tfhd(), track_run(3000))),
        _fragmented(moof(tfhd(), tfhd(track_id=1), track_run(3000))),
        ftyp() + moof(tfhd(), track_run(3000)) + box(b"moov", trak(48_000)),
        ftyp()
        + box(b"moov", header_box(b"mvhd", 1000, 60_000))
        + box(b"moov", header_box(b"mvhd", 1000, 1000)),
        _fragmented(moof()),
        _fragmented(moof(tfhd(), tfdt(0), tfdt(96_000), track_run(3000))),
        _fragmented(moof(tfhd(), tfdt(0), track_run(3000)), defaults=b""),
        _fragmented(moof(tfhd(), tfdt(0), track_run(3000)), defaults=mvex(trex_duration=0)),
        _fragmented(moof(tfhd(default_duration=0), tfdt(0), track_run(3000))),
        _fragmented(moof(tfhd(), tfdt(0), track_run(3, [0, 0, 0]))),
    ],
    ids=[
        "a-fragment-of-a-track-the-movie-lacks",
        "two-tracks-with-one-id",
        "two-defaults-for-one-track",
        "a-fragment-not-starting-with-its-header",
        "a-fragment-with-two-headers",
        "a-fragment-before-the-movie",
        "a-second-movie",
        "an-empty-fragment",
        "two-decode-times-in-one-fragment",
        "no-default-duration",
        "a-zero-default-duration",
        "a-fragment-header-stating-a-zero-default",
        "a-run-whose-samples-take-no-time",
    ],
)
def test_a_fragment_whose_track_is_not_one_answer_is_unknown(recording: bytes) -> None:
    assert measure(recording) is None


def test_the_fragment_duration_the_movie_extends_to_counts() -> None:
    recording = ftyp() + box(
        b"moov", header_box(b"mvhd", 600, 0) + box(b"mvex", box(b"free")) + mvex(mehd=1800)
    )

    assert measure(recording) == pytest.approx(3.0)


def test_a_version_1_fragment_duration_is_read_as_64_bits() -> None:
    mehd = full_box(b"mehd", struct.pack(">Q", 1200), version=1)
    recording = ftyp() + box(b"moov", header_box(b"mvhd", 600, 0) + box(b"mvex", mehd))

    assert measure(recording) == pytest.approx(2.0)


def test_box_sizes_of_one_and_zero_are_the_large_and_the_open_ended() -> None:
    moov_body = header_box(b"mvhd", 1000, 2500)
    large = struct.pack(">I", 1) + b"moov" + struct.pack(">Q", 16 + len(moov_body)) + moov_body
    open_ended = struct.pack(">I", 0) + b"moov" + moov_body

    assert measure(ftyp() + large) == pytest.approx(2.5)
    assert measure(ftyp() + open_ended) == pytest.approx(2.5)


@pytest.mark.parametrize(
    "recording",
    [
        ftyp() + box(b"mdat", b"\x00" * 8),
        ftyp() + box(b"moov", header_box(b"mvhd", 1000, 0xFFFFFFFF)),
        ftyp() + box(b"moov", header_box(b"mvhd", 0, 2500)),
        ftyp()
        + box(b"moov", header_box(b"mvhd", 1000, 0) + box(b"trak"))
        + moof(tfhd(), track_run(4)),
        ftyp()
        + box(b"moov", header_box(b"mvhd", 1000, 0) + trak(None) + mvex(trex_duration=1024))
        + moof(tfhd(), track_run(4)),
        ftyp() + struct.pack(">I", 4) + b"moov",
        ftyp()
        + box(b"moov", trak(48_000))
        + moof(tfhd(), full_box(TRACK_RUN, struct.pack(">I", 9), flags=0x100))
        # Read on past its box, the run's durations would be the media data's bytes.
        + box(b"mdat", b"\x01" * 64),
        ftyp() + box(b"moov", header_box(b"mvhd", 1000, 60_000) + trak(None, timed=[(10, 1024)])),
        ftyp()
        + box(
            b"moov", header_box(b"mvhd", 1000, 1000) + trak(44_100, timed=[(43, 1024)], sized=2584)
        ),
        ftyp()
        + box(
            b"moov",
            header_box(b"mvhd", 1000, 1000)
            + box(
                b"trak",
                box(
                    b"mdia",
                    header_box(b"mdhd", 44_100, 0)
                    # One entry claimed and none written: read on, the entry would be
                    # the sample size box after it, timing as many samples as it sizes.
                    + box(
                        b"minf",
                        box(
                            b"stbl",
                            full_box(b"stts", struct.pack(">I", 1))
                            + full_box(b"stsz", struct.pack(">II", 0, 20)),
                        ),
                    ),
                ),
            ),
        ),
        ftyp() + box(b"moov", header_box(b"mvhd", 1000, 1000) + trak(44_100, timed=[(2584, 0)])),
    ],
    ids=[
        "no-movie",
        "unknown-duration",
        "no-timescale",
        "fragments-without-a-media-track",
        "fragments-without-a-media-timescale",
        "box-smaller-than-its-header",
        "run-longer-than-its-box",
        "samples-timed-without-a-timescale",
        "fewer-samples-timed-than-sized",
        "time-to-sample-table-longer-than-its-box",
        "samples-timed-at-no-time",
    ],
)
def test_an_mp4_without_a_readable_length_is_unknown(recording: bytes) -> None:
    assert measure(recording) is None


# -- MP3 ----------------------------------------------------------------------


def test_an_mp3_is_its_frames_samples_at_their_rate() -> None:
    """A Mattermost voice note: MPEG-1 Layer III, where the platform states no length."""
    assert measure(mp3_frame(417) * 100) == pytest.approx(100 * 1152 / 44_100)


def test_an_mp3_reads_each_frames_padding_and_bitrate() -> None:
    """Walked, not estimated from the first frame: a loud 320 kbit/s frame then
    quiet 32 kbit/s ones is still every frame's length."""
    recording = (
        mp3_frame(1044, bitrate=14) + mp3_frame(418, padding=1) + mp3_frame(104, bitrate=1) * 50
    )
    assert measure(recording) == pytest.approx(52 * 1152 / 44_100)


@pytest.mark.parametrize(
    ("frame", "seconds"),
    [
        (mp3_frame(276, layer=3, bitrate=8), 384 / 44_100),
        (mp3_frame(384, layer=2, bitrate=8, rate=1), 1152 / 48_000),
        (mp3_frame(208, version=2, bitrate=8), 576 / 22_050),
        (mp3_frame(288, version=0, bitrate=4, rate=2), 576 / 8_000),
    ],
    ids=["layer-1", "layer-2", "mpeg-2-layer-3", "mpeg-2.5-layer-3"],
)
def test_every_layer_and_version_counts_its_own_samples(frame: bytes, seconds: float) -> None:
    assert measure(frame * 10) == pytest.approx(10 * seconds)


@pytest.mark.parametrize("footer", [False, True])
def test_an_id3_tag_before_the_frames_is_stepped_over(footer: bool) -> None:
    assert measure(id3(300, footer=footer) + mp3_frame(417) * 4) == pytest.approx(4 * 1152 / 44_100)


def test_a_tag_after_the_last_frame_is_allowed() -> None:
    assert measure(mp3_frame(417) * 4 + b"TAG" + bytes(125)) == pytest.approx(4 * 1152 / 44_100)


def test_more_than_a_tag_after_the_last_frame_is_an_unknown_length() -> None:
    """A decoder resynchronises past junk, so audio hidden behind it would be
    transcribed and not counted."""
    assert measure(mp3_frame(417) * 4 + b"\x00" * 5000 + mp3_frame(417) * 1000) is None


@pytest.mark.parametrize(
    "recording",
    [
        mp3_frame(417, version=1),
        mp3_frame(417, layer=0),
        mp3_frame(417, bitrate=0),
        mp3_frame(417, bitrate=15),
        mp3_frame(417, rate=3),
        mp3_frame(417) + mp3_frame(417, bitrate=15),
    ],
    ids=["reserved-version", "reserved-layer", "free-format", "bad-bitrate", "bad-rate", "later"],
)
def test_a_header_no_encoder_writes_is_an_unknown_length(recording: bytes) -> None:
    assert measure(recording) is None


@pytest.mark.parametrize(
    "recording",
    [b"ID3\x04\x00\x00", id3(64), id3(64) + b"\x00" * 100],
    ids=["truncated-tag", "tag-only", "no-frame-after-the-tag"],
)
def test_an_mp3_without_a_frame_is_unknown(recording: bytes) -> None:
    assert measure(recording) is None


# -- bounded work -------------------------------------------------------------


def test_a_file_of_a_million_empty_elements_is_given_up_on_quickly() -> None:
    """A hostile WebM of two-byte `Void` elements would be a million steps; the
    budget answers unknown long before that."""
    recording = webm() + b"\xec\x80" * 1_000_000
    started = time.monotonic()

    assert measure(recording) is None
    assert time.monotonic() - started < 5


def test_a_run_of_more_samples_than_the_step_cap_is_unknown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(audio_duration, "MAX_ELEMENTS", 50)
    recording = (
        ftyp()
        + box(b"moov", header_box(b"mvhd", 1000, 0) + trak(48_000))
        + moof(tfhd(), tfdt(0), track_run(60, [1024] * 60))
    )

    assert measure(recording) is None


def test_a_time_to_sample_table_of_more_entries_than_the_step_cap_is_unknown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(audio_duration, "MAX_ELEMENTS", 50)
    recording = ftyp() + box(
        b"moov", header_box(b"mvhd", 1000, 0) + trak(48_000, timed=[(1, 1024)] * 60)
    )

    assert measure(recording) is None


def test_a_huge_timecode_is_given_up_on_rather_than_multiplied() -> None:
    """A cluster's Timecode a megabyte wide is refused before it is read as a number."""
    wide = webm(
        segment_info(), ebml(0x1F43B675, ebml(0xE7, b"\xff" * 1_000_000) + simple_block(10))
    )

    started = time.perf_counter()
    assert measure(wide) is None
    assert time.perf_counter() - started < 1.0
