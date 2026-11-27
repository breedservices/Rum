"""Tests for role colour payloads."""

import pytest

import rum
from rum.role import Role, RoleColours
from rum.state import ConnectionState

ROLE_PAYLOAD = {
    "id": "3",
    "name": "role",
    "colors": {
        "primary_color": 0x5865F2,
        "secondary_color": None,
        "tertiary_color": None,
    },
}


class FakeHTTP:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    async def create_role(self, guild_id, *, reason=None, **fields):
        self.calls.append(fields)
        return dict(ROLE_PAYLOAD)

    async def edit_role(self, guild_id, role_id, *, reason=None, **fields):
        self.calls.append(fields)
        return dict(ROLE_PAYLOAD)


def make_guild():
    http = FakeHTTP()
    state = ConnectionState(
        dispatch=lambda *args, **kwargs: None,
        handlers={},
        hooks={},
        http=http,
        loop=None,
        intents=rum.Intents(members=True),
    )
    return state._get_create_guild({"id": "1", "name": "guild"}), http


@pytest.mark.asyncio
async def test_create_role_drops_secondary_without_enhanced_colours():
    guild, http = make_guild()

    await guild.create_role(name="role", colours=RoleColours.holographic())

    assert http.calls[0]["colors"] == {
        "primary_color": RoleColours.HOLOGRAPHIC_PRIMARY.value,
        "secondary_color": None,
        "tertiary_color": None,
    }


@pytest.mark.asyncio
async def test_edit_role_drops_secondary_without_enhanced_colours():
    guild, http = make_guild()
    role = Role(guild=guild, data=dict(ROLE_PAYLOAD), state=guild._state)

    await role.edit(colours=RoleColours.holographic())

    assert http.calls[0]["colors"] == {
        "primary_color": RoleColours.HOLOGRAPHIC_PRIMARY.value,
        "secondary_color": None,
        "tertiary_color": None,
    }
