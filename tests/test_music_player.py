"""Tests for music Player.play track coercion."""

import pytest

pytest.importorskip("nacl")
pytest.importorskip("davey")

from rum.ext.music import Player, Track
from rum.ext.music.filters import Filters


class FakeNode:
    def __init__(self) -> None:
        self.updates: list[tuple[int, dict]] = []

    async def update_player(
        self, guild_id: int, payload: dict, *, no_replace: bool = False
    ) -> None:
        self.updates.append((guild_id, payload))


def make_player() -> tuple[Player, FakeNode]:
    node = FakeNode()
    player = Player.__new__(Player)
    player.node = node
    player.guild_id = 1
    player.filters = Filters()
    player.fading = None
    player._current = None
    player._paused = False
    player._volume = 100
    return player, node


RAW_TRACK = {
    "encoded": "abc123",
    "info": {"title": "Song", "author": "Artist", "length": 12345},
}


@pytest.mark.asyncio
async def test_play_accepts_raw_track_dict() -> None:
    player, node = make_player()

    result = await player.play(RAW_TRACK)

    assert isinstance(result, Track)
    assert result.encoded == "abc123"
    assert result.title == "Song"
    assert player.current is result
    assert node.updates[0][1]["track"] == {"encoded": "abc123"}


@pytest.mark.asyncio
async def test_play_accepts_raw_next_track_dict() -> None:
    player, node = make_player()

    await player.play(Track.from_data(RAW_TRACK), next_track=RAW_TRACK)

    assert node.updates[0][1]["nextTrack"] == {"encoded": "abc123"}


@pytest.mark.asyncio
async def test_play_rejects_non_track() -> None:
    player, _ = make_player()

    with pytest.raises(TypeError):
        await player.play("abc123")  # type: ignore[arg-type]
