"""
The MIT License (MIT)

Copyright (c) 2015-2021 Rapptz
Copyright (c) 2021-2026 Pycord Development
Copyright (c) 2026-present The rum team

Permission is hereby granted, free of charge, to any person obtaining a
copy of this software and associated documentation files (the "Software"),
to deal in the Software without restriction, including without limitation
the rights to use, copy, modify, merge, publish, distribute, sublicense,
and/or sell copies of the Software, and to permit persons to whom the
Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in
all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS
OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING
FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER
DEALINGS IN THE SOFTWARE.

Tests for the native audio, Ogg, RTP, and Opus helpers.
"""

import array
import io
import math
import struct

import pytest

import rum.oggparse as oggparse
import rum.opus as opus
import rum.player as player_module
from rum.sinks.core import RawData
from rum.voice.packets.rtp import RTPPacket
from rum.voice.receive.reader import is_rtcp


def _ogg_page(flag, gran, serial, pagenum, crc, segs, body):
    return (
        b"OggS"
        + struct.pack("<BBQIIIB", 0, flag, gran, serial, pagenum, crc, len(segs))
        + bytes(segs)
        + body
    )


def test_pcm_volume_transformer_matches_reference():
    samples = array.array("h", [0, 1, -1, 1000, -1000, 32767, -32768, 12345, -23456])
    raw = samples.tobytes()

    class Source(player_module.AudioSource):
        def read(self) -> bytes:
            return raw

    for volume in (0.0, 0.25, 0.8, 1.0, 1.5, 2.0, 3.0):
        transformer = player_module.PCMVolumeTransformer(Source(), volume)
        result = transformer.read()
        expected = array.array("h")
        for sample in samples:
            scaled = sample * min(volume, 2.0)
            expected.append(
                int(math.floor(min(32767, max(scaled, -32768))))
            )
        assert result == expected.tobytes()


def test_pcm_volume_transformer_rejects_odd_length():
    class Source(player_module.AudioSource):
        def read(self) -> bytes:
            return b"\x00\x01\x02"

    transformer = player_module.PCMVolumeTransformer(Source(), 0.5)
    with pytest.raises(ValueError):
        transformer.read()


def test_ogg_page_and_stream_parse_packets():
    data = _ogg_page(0, 0, 1, 0, 0, [3, 5], b"abcdefgh")
    page = oggparse.OggPage(io.BytesIO(data[4:]))
    assert (page.flag, page.gran_pos, page.serial, page.pagenum, page.crc) == (
        0,
        0,
        1,
        0,
        0,
    )
    assert page.segnum == 2
    assert page.segtable == b"\x03\x05"
    assert page.data == b"abcdefgh"
    assert list(page.iter_packets()) == [(b"abc", True), (b"defgh", True)]
    assert list(oggparse.OggStream(io.BytesIO(data)).iter_packets()) == [
        b"abc",
        b"defgh",
    ]


def test_ogg_stream_joins_packets_across_pages():
    first = _ogg_page(0, 0, 1, 0, 0, [255, 5], b"a" * 260)
    second = _ogg_page(0, 0, 1, 1, 0, [3], b"xyz")
    packets = list(oggparse.OggStream(io.BytesIO(first + second)).iter_packets())
    assert packets == [b"a" * 260, b"xyz"]


def test_ogg_stream_rejects_bad_magic_and_short_data():
    with pytest.raises(oggparse.OggError):
        list(oggparse.OggStream(io.BytesIO(b"NOPE")).iter_packets())
    with pytest.raises(oggparse.OggError):
        oggparse.OggPage(io.BytesIO(b"\x00" * 4))


def test_rtp_packet_parses_header_csrcs_and_extensions():
    basic = bytes([0x80, 120]) + struct.pack(">HII", 1, 2, 3) + b"hello"
    packet = RTPPacket(basic)
    assert packet.version == 2
    assert packet.payload == 120
    assert (packet.sequence, packet.timestamp, packet.ssrc) == (1, 2, 3)
    assert packet.csrcs == ()
    assert packet.header == basic[:12]
    assert packet.data == b"hello"

    with_csrcs = (
        bytes([0x82, 120])
        + struct.pack(">HII", 1, 2, 3)
        + struct.pack(">II", 10, 20)
        + b"data"
    )
    packet = RTPPacket(with_csrcs)
    assert packet.cc == 2
    assert packet.csrcs == (10, 20)
    assert packet.data == b"data"

    ext = b"\xbe\xde\x00\x01" + bytes([0x11]) + b"ab" + b"\x00"
    extended = bytes([0x90, 120]) + struct.pack(">HII", 1, 2, 3) + ext + b"audio"
    packet = RTPPacket(extended)
    offset = packet.update_extended_header(packet.data)
    assert offset == 8
    assert packet.extension is not None
    assert packet.extension.profile == b"\xbe\xde"
    assert packet.extension.length == 1
    assert packet.extension_data == {1: b"ab"}
    assert packet.data[offset:] == b"audio"


def test_rtp_packet_adjusts_rtpsize():
    packet = RTPPacket(
        bytes([0x80, 120])
        + struct.pack(">HII", 1, 2, 3)
        + b"payload"
        + b"\x01\x02\x03\x04"
    )
    packet.adjust_rtpsize()
    assert packet.nonce == b"\x01\x02\x03\x04"
    assert packet.data == b"payload"


def test_raw_data_parses_rtp_header():
    class Client:
        mode = "xsalsa20_poly1305"

        def _decrypt_xsalsa20_poly1305(self, header, data):
            return bytes(data)

    packet = bytes([0x80, 120]) + struct.pack(">HII", 7, 8, 9) + b"payload"
    raw = RawData(packet, Client())
    assert (raw.sequence, raw.timestamp, raw.ssrc) == (7, 8, 9)
    assert raw.header == packet[:12]
    assert bytes(raw.data) == b"payload"
    assert raw.decrypted_data == b"payload"


def test_is_rtcp():
    assert is_rtcp(bytes([0x80, 200, 0, 1]))
    assert is_rtcp(bytes([0x80, 204, 0, 1]))
    assert not is_rtcp(bytes([0x80, 120, 0, 1]))
    assert not is_rtcp(b"")


def test_opus_encode_decode_roundtrip():
    if not opus._load_default():
        pytest.skip("libopus is not available")
    encoder = opus.Encoder(bitrate=128)
    pcm = b"\x00" * 3840
    encoded = encoder.encode(pcm, 960)
    assert encoded
    assert opus.Decoder.packet_get_nb_frames(encoded) == 1
    assert opus.Decoder.packet_get_nb_channels(encoded) == 2
    assert opus.Decoder.packet_get_samples_per_frame(encoded) == 960
    decoder = opus.Decoder()
    decoded = decoder.decode(encoded, fec=False)
    assert len(decoded) == 3840
    with pytest.raises(opus.OpusError):
        decoder.decode(None, fec=True)


def test_opus_load_errors():
    with pytest.raises(OSError):
        opus.load_opus("definitely-not-a-real-opus-library")
