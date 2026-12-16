"""Regression tests for the leaks fixed in the memory-leak audit.

Each test reproduces the growth path that was reported and checks that the
release path now runs.
"""

import asyncio
import gc
import threading
from types import SimpleNamespace

import pytest

from rum import player as player_module
from rum.cog import Cog
from rum.enums import ComponentType
from rum.ext.music.pool import NodePool
from rum.ext.music.queue import Queue
from rum.gateway import DiscordWebSocket
from rum.guild import Guild
from rum.player import AudioPlayer, AudioSource
from rum.state import ChunkRequest, ConnectionState
from rum.ui import modal as modal_module
from rum.ui.button import Button
from rum.ui.modal import Modal, ModalStore
from rum.ui.view import View, ViewStore


class _FakeWS:
    async def request_chunks(self, guild_id, **kwargs):
        return None


class _FakeGuild:
    id = 123456789


async def test_chunk_request_removed_when_query_times_out(monkeypatch):
    state = object.__new__(ConnectionState)
    state.loop = asyncio.get_running_loop()
    state._chunk_requests = {}
    state._get_guild = lambda gid: None
    state._get_websocket = lambda guild_id, shard_id=None: _FakeWS()

    orig_wait_for = asyncio.wait_for

    async def fast_wait_for(fut, timeout):
        # Shrink the hard-coded 30s timeout of query_members.
        return await orig_wait_for(fut, 0.01)

    monkeypatch.setattr(asyncio, "wait_for", fast_wait_for)

    for _ in range(5):
        with pytest.raises(asyncio.TimeoutError):
            await state.query_members(
                _FakeGuild(),
                query="x",
                limit=5,
                user_ids=None,
                cache=True,
                presences=False,
            )

    assert state._chunk_requests == {}


async def test_chunk_waiter_removed_when_cancelled():
    request = ChunkRequest(1, asyncio.get_running_loop(), lambda gid: None)
    future = request.get_future()
    future.cancel()
    await asyncio.sleep(0)
    assert request.waiters == []


async def test_persistent_view_is_stored_once():
    store = ViewStore(object())
    view = View(timeout=None)
    view.add_item(Button(label="x", custom_id="same"))

    for message_id in range(50):
        store.add_view(view, message_id)

    assert len(store._views) == 1
    assert store._synced_message_views == {}


async def test_colliding_persistent_views_keep_their_own_messages():
    store = ViewStore(object())
    first = View(timeout=None)
    first.add_item(Button(label="x", custom_id="same"))
    second = View(timeout=None)
    second.add_item(Button(label="y", custom_id="same"))

    store.add_view(first, 1)
    store.add_view(second, 2)

    assert store._views[(ComponentType.button.value, None, "same")][0] is first
    assert store._views[(ComponentType.button.value, 2, "same")][0] is second
    assert store._synced_message_views == {2: second}


async def test_dismissed_modal_expires_from_store(monkeypatch):
    monkeypatch.setattr(modal_module, "DEFAULT_MODAL_TIMEOUT", 0.01)
    store = ModalStore(object())
    store.add_modal(Modal(title="t"), 1)
    assert len(store._modals) == 1

    await asyncio.sleep(0.05)

    assert store._modals == {}


async def test_gateway_wait_for_discards_cancelled_waits():
    ws = object.__new__(DiscordWebSocket)
    ws.loop = asyncio.get_running_loop()
    ws._dispatch_listeners = []

    futures = [ws.wait_for("READY", lambda data: True) for _ in range(10)]
    for future in futures:
        future.cancel()
    await asyncio.sleep(0)

    assert ws._dispatch_listeners == []


class _FakeBot:
    def __init__(self):
        self.handlers = {}

    def add_listener(self, func, name):
        self.handlers.setdefault(name, []).append(func)

    def remove_listener(self, func, name=None):
        name = name or func.__name__
        try:
            self.handlers.get(name, []).remove(func)
        except ValueError:
            pass


class _ListenerCog(Cog):
    def __init__(self, bot):
        self.bot = bot

    @Cog.listener("on_message")
    async def message_listener(self, message):
        pass


def test_cog_listener_removed_by_event_name():
    bot = _FakeBot()
    for _ in range(5):
        cog = _ListenerCog(bot)
        cog._inject(bot)
        cog._eject(bot)

    assert bot.handlers.get("on_message", []) == []


def test_music_queue_history_is_bounded():
    queue = Queue(max_size=10, max_history=5)
    for _ in range(50):
        queue.add(object())
        queue.get()

    assert len(queue.history) == 5


def test_node_pool_registry_does_not_retain_bots():
    class FakeBot:
        pass

    before = len(NodePool._pools)
    bots = [FakeBot() for _ in range(5)]
    for bot in bots:
        NodePool(bot)
    assert len(NodePool._pools) == before + 5

    del bots, bot
    gc.collect()

    assert len(NodePool._pools) == before


async def test_audio_player_stop_unblocks_stalled_source():
    class BlockingSource(AudioSource):
        def __init__(self):
            self.released = threading.Event()
            self.entered = threading.Event()

        def read(self):
            self.entered.set()
            self.released.wait()
            return b""

        def is_opus(self):
            return True

        def cleanup(self):
            self.released.set()

    class FakeWS:
        async def speak(self, state):
            pass

    class FakeVoiceClient:
        def __init__(self, loop):
            self.loop = loop
            self.timeout = 1.0
            self.ws = FakeWS()
            self.client = SimpleNamespace(loop=loop)

        def send_audio_packet(self, data, encode=False):
            pass

        def is_connected(self):
            return False

        def wait_until_connected(self, timeout):
            return False

    source = BlockingSource()
    player = AudioPlayer(source, FakeVoiceClient(asyncio.get_running_loop()))
    player.start()
    assert source.entered.wait(1.0)
    player.stop()
    player.join(2.0)

    assert not player.is_alive()


def test_probe_timeout_kills_child(monkeypatch):
    class FakeProc:
        def __init__(self):
            self.killed = False
            self.calls = 0

        def communicate(self, timeout=None):
            self.calls += 1
            if self.calls == 1:
                raise player_module.subprocess.TimeoutExpired(cmd="ffmpeg", timeout=20)
            return (b"Stream #0:0 Audio: opus, 48000 Hz, stereo, 96 kb/s", b"")

        def kill(self):
            self.killed = True

    fake = FakeProc()
    monkeypatch.setattr(player_module.subprocess, "Popen", lambda *a, **k: fake)

    codec, _ = player_module.FFmpegOpusAudio._probe_codec_fallback("source")

    assert fake.killed
    assert codec == "opus"


def test_guild_removal_clears_sound_cache():
    state = object.__new__(ConnectionState)
    state._guilds = {}
    state._emojis = {}
    state._stickers = {}
    state._sounds = {1: object(), 2: object()}
    guild = SimpleNamespace(
        id=1,
        emojis=[],
        stickers=[],
        _sounds={1: SimpleNamespace(id=1)},
    )

    state._remove_guild(guild)

    assert list(state._sounds) == [2]


def test_role_array_cache_is_bounded():
    guild = object.__new__(Guild)
    guild._role_arrays = {}

    for i in range(1100):
        guild._shared_role_ids(range(i))

    assert len(guild._role_arrays) <= 1024
