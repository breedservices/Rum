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

Tests for the HTTP transport.
"""

import asyncio
from contextlib import asynccontextmanager

import h11
import pytest

from rum import transport


class FakeWriter:
    def __init__(self) -> None:
        self.written = bytearray()
        self.closed = False

    def write(self, data: bytes) -> None:
        self.written += data

    async def drain(self) -> None:
        pass

    def close(self) -> None:
        self.closed = True

    async def wait_closed(self) -> None:
        pass

    def is_closing(self) -> bool:
        return self.closed

    def get_extra_info(self, name: str):
        return None


class FakeReader:
    async def read(self, n: int) -> bytes:
        return b""


class ReopeningConnection(transport._Connection):
    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.opens = 0

    async def open(self) -> None:
        self.opens += 1
        self._reader = FakeReader()
        self._writer = FakeWriter()
        self._h11 = h11.Connection(h11.CLIENT)


async def test_send_recovers_from_an_unfinished_response():
    connection = ReopeningConnection("example.com", 443, ssl_context=None, timeout=1)
    await connection.open()
    first_writer = connection._writer
    await connection.send("GET", "/", [("Host", "example.com")], None)

    # The server started a response that was never fully read, e.g. because
    # the request timed out or was cancelled.
    connection._h11.receive_data(b"HTTP/1.1 200 OK\r\ncontent-length: 5\r\n\r\nab")
    assert connection._h11.their_state is not h11.DONE

    # Reusing the connection must not raise LocalProtocolError.
    await connection.send("GET", "/", [("Host", "example.com")], None)

    assert connection.opens == 2
    assert first_writer.closed


async def test_connection_is_closed_when_the_request_fails(monkeypatch):
    connections = []

    class FakeConnection:
        def __init__(self, host, port, *, ssl_context, timeout) -> None:
            self.closed = False
            self._lock = asyncio.Lock()
            connections.append(self)

        async def open(self) -> None:
            pass

        async def close(self) -> None:
            self.closed = True

    monkeypatch.setattr(transport, "_Connection", FakeConnection)
    session = transport.Session()

    with pytest.raises(RuntimeError):
        async with session._connection("example.com", 443):
            raise RuntimeError("boom")

    assert connections[0].closed
    await session.aclose()


async def test_request_replaces_a_conflicting_content_length(monkeypatch):
    sent = {}

    class FakeConnection:
        async def send(self, method, target, headers, body) -> None:
            sent["headers"] = headers

        async def receive(self) -> transport.Response:
            return transport.Response(204, [], b"")

    @asynccontextmanager
    async def fake_connection(self, host, port):
        yield FakeConnection()

    monkeypatch.setattr(transport.Session, "_connection", fake_connection)
    session = transport.Session()

    await session._request(
        "POST",
        "https://example.com/api",
        headers={"content-length": "999", "X-Test": "1"},
        body=b"abc",
    )

    lengths = [
        value for key, value in sent["headers"] if key.lower() == "content-length"
    ]
    assert lengths == ["3"]
    assert ("X-Test", "1") in sent["headers"]
