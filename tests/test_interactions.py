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

Tests for interaction responses, including Activity launches.
"""

import pytest

import rum
from rum.enums import InteractionResponseType
from rum.errors import InteractionResponded
from rum.interactions import Interaction, InteractionCallback
from rum.state import ConnectionState
from rum.webhook.async_ import async_context

INTERACTION_PAYLOAD = {
    "id": "1234",
    "type": 2,
    "token": "token",
    "version": 1,
    "application_id": "999",
    "data": {"id": "555", "name": "games", "type": 1},
    "user": {"id": "42", "username": "user", "discriminator": "0", "avatar": None},
}

ACTIVITY_INSTANCE_ID = "i-1276580072400224306-gc-912952092627435520-912954213460484116"


class FakeHTTP:
    def __init__(self) -> None:
        self.proxy = None
        self.proxy_auth = None
        self._HTTPClient__session = object()


class FakeAdapter:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    async def create_interaction_response(
        self, interaction_id, token, *, type, data=None, **kwargs
    ):
        self.calls.append(
            {
                "interaction_id": interaction_id,
                "token": token,
                "type": type,
                "data": data,
            }
        )
        return {
            "interaction": {
                "id": str(interaction_id),
                "type": 2,
                "activity_instance_id": ACTIVITY_INSTANCE_ID,
            },
            "resource": {
                "type": type,
                "activity_instance": {"id": ACTIVITY_INSTANCE_ID},
            },
        }


def make_interaction() -> tuple[Interaction, FakeAdapter]:
    state = ConnectionState(
        dispatch=lambda *args, **kwargs: None,
        handlers={},
        hooks={},
        http=FakeHTTP(),
        loop=None,
        intents=rum.Intents.none(),
    )
    interaction = Interaction(data=dict(INTERACTION_PAYLOAD), state=state)
    adapter = FakeAdapter()
    async_context.set(adapter)
    return interaction, adapter


def test_launch_activity_enum_value():
    assert InteractionResponseType.launch_activity.value == 12


async def test_launch_activity_sends_type_without_data():
    interaction, adapter = make_interaction()

    returned = await interaction.response.launch_activity()

    assert returned is interaction
    assert interaction.response.is_done()
    assert adapter.calls == [
        {
            "interaction_id": 1234,
            "token": "token",
            "type": 12,
            "data": None,
        }
    ]
    assert interaction.callback is not None
    assert interaction.callback.activity_instance_id == ACTIVITY_INSTANCE_ID


async def test_launch_activity_twice_raises():
    interaction, _ = make_interaction()
    await interaction.response.launch_activity()

    with pytest.raises(InteractionResponded):
        await interaction.response.launch_activity()


def test_interaction_callback_activity_instance_id_optional():
    callback = InteractionCallback({"id": "1", "type": 2})
    assert callback.activity_instance_id is None

    callback = InteractionCallback(
        {"id": "1", "type": 2, "activity_instance_id": ACTIVITY_INSTANCE_ID}
    )
    assert callback.activity_instance_id == ACTIVITY_INSTANCE_ID
