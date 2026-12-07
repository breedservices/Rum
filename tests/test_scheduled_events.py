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

Tests for scheduled event subscriber counts.
"""

import rum
from rum.member import Member
from rum.scheduled_events import ScheduledEvent
from rum.state import ConnectionState

GUILD_ID = 1
EVENT_ID = 10
USER_ID = 2

USER_PAYLOAD = {
    "id": str(USER_ID),
    "username": "user",
    "discriminator": "0",
    "avatar": None,
}


class FakeHTTP:
    def __init__(self) -> None:
        self._HTTPClient__session = object()


def make_state() -> ConnectionState:
    return ConnectionState(
        dispatch=lambda *args, **kwargs: None,
        handlers={},
        hooks={},
        http=FakeHTTP(),
        loop=None,
        intents=rum.Intents.none(),
    )


def make_event(
    state: ConnectionState, *, user_count: int | None = None
) -> ScheduledEvent:
    guild = state._get_create_guild({"id": str(GUILD_ID), "name": "guild"})
    member = Member(
        guild=guild,
        data={"user": dict(USER_PAYLOAD), "roles": []},
        state=state,
    )
    guild._members[member.id] = member

    data = {
        "id": str(EVENT_ID),
        "name": "event",
        "scheduled_start_time": "2026-01-01T00:00:00+00:00",
        "status": 1,
        "entity_metadata": {"location": "somewhere"},
    }
    if user_count is not None:
        data["user_count"] = user_count

    event = ScheduledEvent(state=state, guild=guild, creator=None, data=data)
    guild._add_scheduled_event(event)
    return event


def subscription_payload() -> dict:
    return {
        "guild_id": str(GUILD_ID),
        "user_id": str(USER_ID),
        "guild_scheduled_event_id": str(EVENT_ID),
    }


def test_user_add_initializes_missing_count():
    state = make_state()
    event = make_event(state)
    assert event.subscriber_count is None

    state.parse_guild_scheduled_event_user_add(subscription_payload())

    assert event.subscriber_count == 1


def test_user_remove_does_not_go_negative():
    state = make_state()
    event = make_event(state)
    assert event.subscriber_count is None

    state.parse_guild_scheduled_event_user_remove(subscription_payload())

    assert event.subscriber_count == 0


def test_counts_update_when_known():
    state = make_state()
    event = make_event(state, user_count=5)

    state.parse_guild_scheduled_event_user_add(subscription_payload())
    assert event.subscriber_count == 6

    state.parse_guild_scheduled_event_user_remove(subscription_payload())
    assert event.subscriber_count == 5
