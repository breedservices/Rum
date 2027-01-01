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

Tests for the gateway transport: the websocket and the zstd compression.
"""

import asyncio
import json
import sys
from types import SimpleNamespace

import h11
import pytest
import wsproto
from wsproto.connection import Connection as WSConnection
from wsproto.events import Message
from wsproto.utilities import generate_accept_token

from rum import AutoShardedClient, Client, Intents
from rum.activity import Activity
from rum.cache import _native as native
from rum.enums import ActivityType, ClientPlatform
from rum.gateway import DiscordWebSocket, _WebSocketAdapter, _ZstdStream
from rum.http import HTTPClient
from rum.state import ConnectionState

HAS_ETF = native is not None and hasattr(native, "etf_pack")
requires_etf = pytest.mark.skipif(not HAS_ETF, reason="native ETF support is unavailable")

try:  # Python 3.14 and later
    from compression import zstd

    def compress(data: bytes) -> bytes:
        return zstd.compress(data)

except ImportError:  # pragma: no cover
    from backports import zstd

    def compress(data: bytes) -> bytes:
        return zstd.compress(data)


async def _echo_server(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
    """A websocket server that answers with a message and closes."""
    http = h11.Connection(h11.SERVER)
    key = ""
    while True:
        event = http.next_event()
        if isinstance(event, h11.Request):
            key = dict(event.headers).get(b"sec-websocket-key", b"")
            break
        if event is h11.NEED_DATA:
            data = await reader.read(65536)
            if not data:
                writer.close()
                return
            http.receive_data(data)

    writer.write(
        http.send(
            h11.InformationalResponse(
                status_code=101,
                headers=[
                    ("Upgrade", "websocket"),
                    ("Connection", "Upgrade"),
                    (
                        "Sec-WebSocket-Accept",
                        generate_accept_token(key).decode("latin-1"),
                    ),
                ],
            )
        )
    )
    await writer.drain()

    connection = WSConnection(wsproto.ConnectionType.SERVER)
    while True:
        data = await reader.read(65536)
        if not data:
            break
        connection.receive_data(data)
        event = next(connection.events(), None)
        if event is None:
            continue
        if isinstance(event, Message):
            writer.write(connection.send(Message(data="hello")))
            await writer.drain()
            writer.write(connection.send(wsproto.events.CloseConnection(code=4000)))
            await writer.drain()
            break
    writer.close()


@pytest.mark.asyncio
async def test_the_gateway_sends_and_receives():
    """The gateway talks to a websocket server."""
    server = await asyncio.start_server(_echo_server, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    client = HTTPClient()
    try:
        socket = await client.ws_connect(f"ws://127.0.0.1:{port}")
        adapter = _WebSocketAdapter(socket)
        await adapter.send_str("ping")
        assert await adapter.receive(timeout=5) == "hello"
        assert await adapter.receive(timeout=5) is None
        assert adapter.closed
        assert adapter.close_code == 4000
    finally:
        await client.close()
        server.close()


@pytest.mark.asyncio
async def test_the_gateway_reads_a_message_over_several_messages():
    """A gateway message can be split over several websocket messages."""
    stream = _ZstdStream()
    event = {"op": 0, "t": "RESUMED", "s": 3, "d": {}}
    compressed = compress(json.dumps(event).encode())

    assert stream.message(compressed[:5]) is None
    assert stream.message(compressed[5:]) == json.dumps(event)


@pytest.mark.asyncio
async def test_the_gateway_decompresses_a_zstd_message():
    """A compressed gateway message is decompressed."""
    server = await asyncio.start_server(_echo_server, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    client = HTTPClient()
    try:
        socket = await client.ws_connect(f"ws://127.0.0.1:{port}")
        gateway = DiscordWebSocket(socket, loop=asyncio.get_running_loop())
        gateway.shard_id = 0
        gateway._discord_parsers = {}
        received = []
        gateway._dispatch = lambda event, *args: received.append((event, args))

        event = {"op": 0, "t": "RESUMED", "s": 3, "d": {}}
        await gateway.received_message(compress(json.dumps(event).encode()))

        assert received[0][0] == "socket_event_type"
        assert received[0][1] == ("RESUMED",)
    finally:
        await client.close()
        server.close()


@pytest.mark.asyncio
async def test_the_bot_gateway_reports_the_identify_concurrency():
    """The bot gateway call reports how many shards may identify at once."""
    client = HTTPClient()

    async def request(route, **kwargs):
        return {
            "shards": 512,
            "url": "wss://gateway.discord.gg",
            "session_start_limit": {"max_concurrency": 16},
        }

    client.request = request
    try:
        shards, gateway, max_concurrency = await client.get_bot_gateway()
    finally:
        await client.close()

    assert shards == 512
    assert max_concurrency == 16
    assert gateway.startswith("wss://gateway.discord.gg?encoding=json")


@pytest.mark.asyncio
async def test_shards_identify_in_buckets(monkeypatch):
    """Shards identify in groups of max_concurrency, five seconds apart."""
    client = AutoShardedClient(intents=Intents.default(), shard_count=None)
    launched = []
    sleeps = []

    async def get_bot_gateway():
        return 5, "wss://gateway.discord.gg", 2

    async def launch_shard(gateway, shard_id, *, initial=False):
        launched.append((shard_id, initial))

    async def sleep(delay):
        sleeps.append(delay)

    monkeypatch.setattr(client.http, "get_bot_gateway", get_bot_gateway)
    monkeypatch.setattr(client, "launch_shard", launch_shard)
    monkeypatch.setattr(asyncio, "sleep", sleep)

    await client.launch_shards()

    assert [shard_id for shard_id, _ in launched] == [0, 1, 2, 3, 4]
    assert launched[0][1] is True
    assert all(initial is False for _, initial in launched[1:])
    assert sleeps == [5.0, 5.0]


def make_state(**options):
    return ConnectionState(
        dispatch=lambda *args, **kwargs: None,
        handlers={},
        hooks={},
        http=None,
        loop=None,
        intents=Intents.default(),
        **options,
    )


def test_disabled_events_are_normalized():
    state = make_state(disabled_events=["typing_start", "MESSAGE_CREATE"])
    assert state.disabled_events == frozenset({"TYPING_START", "MESSAGE_CREATE"})


def test_disabled_events_reject_required_events():
    with pytest.raises(ValueError, match="READY"):
        make_state(disabled_events=["ready"])


def test_disabled_events_reject_non_strings():
    with pytest.raises(TypeError, match="event name strings"):
        make_state(disabled_events=[1])


@pytest.mark.asyncio
async def test_gateway_skips_parsers_for_disabled_events():
    gateway = DiscordWebSocket(object(), loop=asyncio.get_running_loop())
    gateway.shard_id = 0
    gateway._disabled_events = frozenset({"TYPING_START"})
    calls = []
    gateway._discord_parsers = {
        "TYPING_START": lambda data: calls.append(("typing", data)),
        "MESSAGE_CREATE": lambda data: calls.append(("message", data)),
    }

    await gateway.received_message(
        json.dumps({"op": 0, "t": "TYPING_START", "s": 1, "d": {"x": 1}})
    )
    await gateway.received_message(
        json.dumps({"op": 0, "t": "MESSAGE_CREATE", "s": 2, "d": {"y": 2}})
    )

    assert calls == [("message", {"y": 2})]


@pytest.mark.asyncio
async def test_from_client_wires_disabled_events(monkeypatch):
    state = make_state(disabled_events=["typing_start"])

    class FakeHTTP:
        token = "token"

        async def get_gateway(self):
            return "wss://example.invalid"

        async def ws_connect(self, gateway):
            return object()

    client = SimpleNamespace(
        http=FakeHTTP(),
        loop=asyncio.get_running_loop(),
        _connection=state,
        dispatch=lambda *args: None,
        _enable_debug_events=False,
    )

    async def noop(self, *args, **kwargs):
        return None

    monkeypatch.setattr(DiscordWebSocket, "poll_event", noop)
    monkeypatch.setattr(DiscordWebSocket, "identify", noop)

    ws = await DiscordWebSocket.from_client(client)
    assert ws._disabled_events == frozenset({"TYPING_START"})


@requires_etf
def test_etf_pack_unpack_roundtrip():
    event = {
        "op": 0,
        "t": "MESSAGE_CREATE",
        "s": 1,
        "d": {
            "content": "héllo",
            "id": "123456789012345678",
            "flags": 0,
            "ok": True,
            "empty": None,
            "ratio": 1.5,
            "items": [1, 2, 3],
            "tags": ["a", "b"],
            "tuple": (1, "x"),
            "raw": b"\xff\x00",
        },
    }
    packed = native.etf_pack(event)
    assert isinstance(packed, bytes)
    assert packed[0] == 131
    assert native.etf_unpack(packed) == event


@requires_etf
def test_etf_unpack_prefix_handles_partial_terms():
    packed = native.etf_pack({"op": 1, "d": 3})
    assert native.etf_unpack_prefix(packed[:3]) is None
    payload, consumed = native.etf_unpack_prefix(packed + b"trailing")
    assert payload == {"op": 1, "d": 3}
    assert consumed == len(packed)


@requires_etf
def test_etf_unpack_gateway_uses_native_message_payload():
    payload = {
        "id": "123456789012345678",
        "channel_id": "223456789012345678",
        "author": {
            "id": "323456789012345678",
            "username": "tester",
            "discriminator": "0",
            "avatar": None,
        },
        "content": "hello",
        "timestamp": "2024-01-01T00:00:00+00:00",
        "edited_timestamp": None,
        "tts": False,
        "mention_everyone": False,
        "mentions": [],
        "mention_roles": [],
        "attachments": [],
        "embeds": [],
        "pinned": False,
        "type": 0,
    }
    event = {"op": 0, "t": "MESSAGE_CREATE", "s": 1, "d": payload}
    packed = native.etf_pack(event)

    decoded, consumed = native.etf_unpack_gateway_prefix(packed)

    assert consumed == len(packed)
    assert decoded["t"] == "MESSAGE_CREATE"
    assert type(decoded["d"]).__name__ == "NativeMessagePayload"
    assert decoded["d"]["content"] == "hello"
    assert decoded["d"].get("flags") is None


@requires_etf
def test_etf_gateway_uses_native_payloads_for_hot_events():
    message = {
        "id": "123456789012345678",
        "channel_id": "223456789012345678",
        "guild_id": "323456789012345678",
        "author": {
            "id": "423456789012345678",
            "username": "tester",
            "discriminator": "0",
            "avatar": None,
        },
        "content": "hello",
        "timestamp": "2024-01-01T00:00:00+00:00",
        "edited_timestamp": None,
        "tts": False,
        "mention_everyone": False,
        "mentions": [],
        "mention_roles": [],
        "attachments": [],
        "embeds": [],
        "pinned": False,
        "type": 0,
    }
    member = {
        "guild_id": "323456789012345678",
        "user": message["author"],
        "roles": [],
        "joined_at": "2024-01-01T00:00:00+00:00",
    }
    for event_name, data, expected_type in (
        ("MESSAGE_UPDATE", message, "NativeMessagePayload"),
        ("GUILD_MEMBER_ADD", member, "NativeMemberPayload"),
        ("GUILD_MEMBER_UPDATE", member, "NativeMemberPayload"),
    ):
        event = {"op": 0, "t": event_name, "s": 1, "d": data}
        packed = native.etf_pack(event)
        decoded, consumed = native.etf_unpack_gateway_prefix(packed)
        assert consumed == len(packed)
        assert type(decoded["d"]).__name__ == expected_type


@requires_etf
def test_etf_unpack_maps_atoms_to_python_values():
    packed = b"\x83t\x00\x00\x00\x01w\x02okw\x04true"
    assert native.etf_unpack(packed) == {"ok": True}


@requires_etf
@pytest.mark.asyncio
async def test_the_gateway_decodes_etf_zstd_messages():
    gateway = DiscordWebSocket(
        object(), loop=asyncio.get_running_loop(), encoding="etf"
    )
    gateway.shard_id = 0
    gateway._discord_parsers = {}
    received = []
    gateway._dispatch = lambda event, *args: received.append((event, args))

    event = {"op": 0, "t": "RESUMED", "s": 3, "d": {"x": 1}}
    await gateway.received_message(compress(native.etf_pack(event)))

    assert received == [("socket_event_type", ("RESUMED",))]


@requires_etf
@pytest.mark.asyncio
async def test_the_gateway_reads_an_etf_message_over_several_messages():
    stream = _ZstdStream("etf")
    event = {"op": 0, "t": "RESUMED", "s": 3, "d": {}}
    compressed = compress(native.etf_pack(event))

    assert stream.message(compressed[:5]) is None
    assert stream.message(compressed[5:]) == event


@requires_etf
@pytest.mark.asyncio
async def test_the_gateway_sends_etf_payloads():
    class FakeSocket:
        closed = False
        close_code = None

        def __init__(self):
            self.sent = []

        async def send(self, data):
            self.sent.append(data)

    socket = FakeSocket()
    gateway = DiscordWebSocket(
        socket, loop=asyncio.get_running_loop(), encoding="etf"
    )
    gateway.shard_id = 0

    await gateway.send_as_json({"op": 1, "d": None})
    await gateway.send_heartbeat({"op": 1, "d": 3})

    assert isinstance(socket.sent[0], bytes)
    assert native.etf_unpack(socket.sent[0]) == {"op": 1, "d": None}
    assert native.etf_unpack(socket.sent[1]) == {"op": 1, "d": 3}


def test_client_platform_option():
    client = Client(intents=Intents.default(), platform="vr")
    assert client.platform is ClientPlatform.vr
    assert client._connection.platform == "vr"

    client = Client(intents=Intents.default(), platform=ClientPlatform.mobile)
    assert client.platform is ClientPlatform.mobile

    with pytest.raises(ValueError, match="platform"):
        Client(intents=Intents.default(), platform="console")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("platform", "expected"),
    [
        (
            "desktop",
            {"os": sys.platform, "browser": "rum", "device": "rum"},
        ),
        (
            "mobile",
            {
                "os": "android",
                "browser": "Discord Android",
                "device": "Discord Android",
            },
        ),
        (
            "vr",
            {
                "os": "android",
                "browser": "Discord VR",
                "device": "Discord VR",
            },
        ),
    ],
)
async def test_identify_properties_follow_platform(platform, expected, monkeypatch):
    state = make_state(platform=platform)
    gateway = DiscordWebSocket(object(), loop=asyncio.get_running_loop())
    gateway.token = "token"
    gateway._connection = state
    gateway.shard_id = 0
    gateway.shard_count = None
    gateway.capabilities = 0
    gateway._initial_identify = True
    sent = []

    async def send_as_json(payload):
        sent.append(payload)

    async def call_hooks(*args, **kwargs):
        return None

    gateway.send_as_json = send_as_json
    gateway.call_hooks = call_hooks

    await gateway.identify()

    assert sent[0]["d"]["properties"] == expected


@requires_etf
@pytest.mark.asyncio
async def test_the_gateway_sends_etf_presence_payloads():
    class FakeSocket:
        closed = False
        close_code = None

        def __init__(self):
            self.sent = []

        async def send(self, data):
            self.sent.append(data)

    socket = FakeSocket()
    gateway = DiscordWebSocket(
        socket, loop=asyncio.get_running_loop(), encoding="etf"
    )
    gateway.shard_id = 0

    activity = Activity(name="Custom Status", type=ActivityType.custom, state="hello")
    await gateway.change_presence(activity=activity, status="online")

    assert len(socket.sent) == 1
    assert isinstance(socket.sent[0], bytes)
    payload = native.etf_unpack(socket.sent[0])
    assert payload == {
        "op": DiscordWebSocket.PRESENCE,
        "d": {
            "activities": [activity.to_dict()],
            "afk": False,
            "since": 0.0,
            "status": "online",
        },
    }


@requires_etf
def test_native_zstd_decompressor_handles_a_split_stream():
    data = b"hello world" * 100
    compressed = compress(data)
    decompressor = native.ZstdDecompressor()
    output = bytearray()
    for index in range(0, len(compressed), 3):
        output.extend(decompressor.decompress(compressed[index : index + 3]))
    assert bytes(output) == data


@requires_etf
def test_client_accepts_etf_gateway_encoding():
    client = Client(intents=Intents.default(), gateway_encoding="etf")
    assert client.gateway_encoding == "etf"
    assert client._connection.gateway_encoding == "etf"


@requires_etf
@pytest.mark.asyncio
async def test_from_client_uses_etf_gateway_encoding(monkeypatch):
    state = make_state(gateway_encoding="etf")

    class FakeHTTP:
        token = "token"
        encoding = None
        gateway = None

        async def get_gateway(self, *, encoding="json"):
            self.encoding = encoding
            self.gateway = f"wss://example.invalid?encoding={encoding}"
            return self.gateway

        async def ws_connect(self, gateway):
            return object()

    http = FakeHTTP()
    client = SimpleNamespace(
        http=http,
        loop=asyncio.get_running_loop(),
        _connection=state,
        dispatch=lambda *args: None,
        _enable_debug_events=False,
    )

    async def noop(self, *args, **kwargs):
        return None

    monkeypatch.setattr(DiscordWebSocket, "poll_event", noop)
    monkeypatch.setattr(DiscordWebSocket, "identify", noop)

    ws = await DiscordWebSocket.from_client(client)
    assert ws._encoding == "etf"
    assert http.encoding == "etf"
    assert ws.gateway.startswith("wss://example.invalid?")
    assert "encoding=etf" in ws.gateway
    assert "compress=zstd-stream" in ws.gateway
