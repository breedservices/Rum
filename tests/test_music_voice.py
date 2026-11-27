"""Tests for voice credentials forwarded to music nodes."""

import pytest

pytest.importorskip("nacl")
pytest.importorskip("davey")

from rum.ext.music import Player


class FakeNode:
    def __init__(self) -> None:
        self.updates: list[tuple[int, dict]] = []

    async def update_player(
        self, guild_id: int, payload: dict, *, no_replace: bool = False
    ) -> None:
        self.updates.append((guild_id, payload))


def make_player(endpoint: str) -> tuple[Player, FakeNode]:
    node = FakeNode()
    player = Player.__new__(Player)
    player.node = node
    player.guild_id = 1
    player._channel_id = 2
    player._session_id = "session"
    player._voice_server = {"token": "token", "endpoint": endpoint}
    return player, node


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "endpoint, expected",
    [
        ("sweetwater-12345.discord.media:2048", "sweetwater-12345.discord.media:2048"),
        (
            "wss://sweetwater-12345.discord.media:2048",
            "sweetwater-12345.discord.media:2048",
        ),
    ],
)
async def test_voice_endpoint_keeps_port(endpoint: str, expected: str) -> None:
    player, node = make_player(endpoint)

    await player._maybe_send_voice()

    voice = node.updates[0][1]["voice"]
    assert voice["endpoint"] == expected
    assert voice["sessionId"] == "session"
    assert voice["channelId"] == "2"
