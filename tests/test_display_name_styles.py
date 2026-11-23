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

Tests for display name style support.
"""

import pytest

import rum
from rum.colour import Colour
from rum.enums import DisplayNameEffect, DisplayNameFont
from rum.errors import InvalidArgument
from rum.member import Member
from rum.state import ConnectionState
from rum.user import ClientUser

USER_PAYLOAD = {
    "id": "2",
    "username": "bot",
    "discriminator": "0",
    "avatar": None,
}
MEMBER_PAYLOAD = {"user": USER_PAYLOAD, "roles": []}


class FakeHTTP:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    async def edit_member(self, guild_id, user_id, *, reason=None, **fields):
        self.calls.append(("member", guild_id, user_id, reason, fields))
        return dict(MEMBER_PAYLOAD)

    async def edit_profile(self, payload):
        self.calls.append(("profile", payload))
        return dict(USER_PAYLOAD)


def make_member(*, is_me: bool = True) -> tuple[Member, FakeHTTP]:
    http = FakeHTTP()
    state = ConnectionState(
        dispatch=lambda *args, **kwargs: None,
        handlers={},
        hooks={},
        http=http,
        loop=None,
        intents=rum.Intents(members=True),
    )
    if is_me:
        state.user = ClientUser(state=state, data=dict(USER_PAYLOAD))
    guild = state._get_create_guild({"id": "1", "name": "guild"})
    return Member(guild=guild, data=dict(MEMBER_PAYLOAD), state=state), http


def test_enum_values():
    assert int(DisplayNameFont.pixelify) == 8
    assert int(DisplayNameFont.default) == 11
    assert int(DisplayNameEffect.gradient) == 2
    assert int(DisplayNameEffect.glow) == 6


@pytest.mark.asyncio
async def test_member_edit_sends_style_to_me_endpoint():
    member, http = make_member()

    await member.edit(
        display_name_font=DisplayNameFont.pixelify,
        display_name_effect=DisplayNameEffect.gradient,
        display_name_colors=[0x5865F2, 0xEB459E],
    )

    assert http.calls == [
        (
            "member",
            1,
            "@me",
            None,
            {
                "display_name_font_id": 8,
                "display_name_effect_id": 2,
                "display_name_colors": [5793266, 15418782],
            },
        )
    ]


@pytest.mark.asyncio
async def test_member_edit_accepts_colour_objects_and_resets_with_none():
    member, http = make_member()

    await member.edit(
        display_name_font=None,
        display_name_effect=None,
        display_name_colors=None,
    )
    assert http.calls[0][4] == {
        "display_name_font_id": None,
        "display_name_effect_id": None,
        "display_name_colors": None,
    }

    await member.edit(display_name_colors=[Colour.blurple()])
    assert http.calls[1][4] == {"display_name_colors": [Colour.blurple().value]}


@pytest.mark.asyncio
async def test_member_edit_merges_nick_and_style_into_one_request():
    member, http = make_member()

    await member.edit(nick="nick", display_name_font=DisplayNameFont.pixelify)

    assert len(http.calls) == 1
    assert http.calls[0][2] == "@me"
    assert http.calls[0][4] == {"nick": "nick", "display_name_font_id": 8}


@pytest.mark.asyncio
async def test_member_edit_rejects_other_members_and_too_many_colours():
    member, http = make_member(is_me=False)

    with pytest.raises(InvalidArgument):
        await member.edit(display_name_font=DisplayNameFont.pixelify)
    assert http.calls == []

    member, http = make_member()
    with pytest.raises(InvalidArgument):
        await member.edit(display_name_colors=[1, 2, 3])
    assert http.calls == []


@pytest.mark.asyncio
async def test_client_user_edit_sends_global_style():
    member, http = make_member()
    client_user = member._state.user

    await client_user.edit(
        display_name_font=DisplayNameFont.pixelify,
        display_name_effect=DisplayNameEffect.neon,
        display_name_colors=[0xFFFFFF],
    )

    assert http.calls == [
        (
            "profile",
            {
                "display_name_font_id": 8,
                "display_name_effect_id": 3,
                "display_name_colors": [16777215],
            },
        )
    ]
