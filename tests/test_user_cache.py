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

Tests for the user cache eviction behaviour.
"""

import copy
import gc
import pickle
import time
import weakref
from collections.abc import MutableMapping
from types import SimpleNamespace

import pytest

import rum
from rum.cache import CacheRule, LRUCache, NativeDict, RuledCache
from rum.member import Member
from rum.raw_models import AutoModActionExecutionEvent
from rum.state import ConnectionState


def _make_state(provider=None) -> ConnectionState:
    return ConnectionState(
        dispatch=lambda *args, **kwargs: None,
        handlers={},
        hooks={},
        http=None,
        loop=None,
        intents=rum.Intents(members=True),
        cache_provider=provider,
    )


def test_default_provider_keeps_object_references():
    provider = rum.DefaultCacheProvider()
    assert provider.keeps_object_references is True


def test_in_memory_cache_keeps_the_user():
    state = _make_state()
    payload = {
        "id": "2",
        "username": "someone",
        "discriminator": "1234",
        "avatar": None,
    }
    state.store_user(payload)
    assert len(state._users) == 1

    gc.collect()
    # The cache holds a reference to the user, so it is not evicted.
    assert len(state._users) == 1


def test_external_cache_is_not_evicted():
    class ExternalProvider(rum.DefaultCacheProvider):
        def __init__(self):
            super().__init__()
            self.keeps_object_references = False

    state = _make_state(ExternalProvider())
    payload = {
        "id": "2",
        "username": "someone",
        "discriminator": "1234",
        "avatar": None,
    }
    state.store_user(payload)
    assert len(state._users) == 1

    gc.collect()
    # The cache does not hold on to the object, so the eviction has to be
    # skipped, otherwise the entry would be dropped straight away.
    assert len(state._users) == 1


def test_lru_cache_drops_the_least_recently_used_entry():
    cache = LRUCache(2)
    cache["a"] = 1
    cache["b"] = 2
    cache["a"]
    cache["c"] = 3
    assert "b" not in cache
    assert "a" in cache
    assert len(cache) == 2


def test_provider_bounds_the_user_and_member_caches():
    provider = rum.DefaultCacheProvider(max_users=10, max_members=5, max_polls=5)
    assert isinstance(provider.create_user_cache(), LRUCache)
    assert isinstance(provider.create_guild_member_cache(None), LRUCache)
    assert isinstance(provider.create_poll_cache(), LRUCache)
    assert not isinstance(rum.DefaultCacheProvider().create_user_cache(), LRUCache)
    assert type(rum.DefaultCacheProvider(max_polls=None).create_poll_cache()) in (
        dict,
        NativeDict,
    )


def test_cache_without_a_rule_is_a_plain_dict():
    provider = rum.DefaultCacheProvider()
    assert type(provider.create_guild_cache()) in (dict, NativeDict)
    assert type(provider.create_guild_member_cache(None)) in (dict, NativeDict)


def test_cache_key_cycles_are_collected():
    class Key:
        pass

    for make in (lambda: LRUCache(4), lambda: RuledCache({}, CacheRule(max_entries=4))):
        cache = make()
        key = Key()
        key.cache = cache
        cache[key] = "value"
        ref = weakref.ref(key)
        del cache, key
        gc.collect()
        assert ref() is None


def test_expired_ruled_entries_are_cleared_when_iterated():
    cache = RuledCache({}, CacheRule(ttl=0.01))
    cache[1] = "a"
    time.sleep(0.02)
    assert list(cache) == []
    assert len(cache) == 0
    assert len(cache._stamps) == 0


def test_native_map_is_a_dict_alias():
    from rum import cache as cache_module

    assert cache_module.NativeMap is dict
    if cache_module._native is not None:
        assert cache_module._native.NativeMap is dict


def test_native_dict_behaves_like_a_dict():
    cache = NativeDict()
    cache[1] = "one"
    cache["two"] = 2
    cache[(3, 4)] = "tuple"
    assert cache[1] == "one"
    assert cache["two"] == 2
    assert cache[(3, 4)] == "tuple"
    assert list(cache) == [1, "two", (3, 4)]
    assert list(cache.keys()) == [1, "two", (3, 4)]
    assert list(cache.values()) == ["one", 2, "tuple"]
    assert list(cache.items()) == [(1, "one"), ("two", 2), ((3, 4), "tuple")]
    assert cache.get("missing", "default") == "default"
    assert cache.setdefault("two", 9) == 2
    assert cache.setdefault("three", 3) == 3
    assert cache.pop("two") == 2
    assert cache.pop("missing", None) is None
    assert cache.popitem() == ("three", 3)
    assert cache == {1: "one", (3, 4): "tuple"}
    assert len(cache) == 2
    assert "two" not in cache
    cache.update([("a", 1)], b=2)
    assert cache["a"] == 1 and cache["b"] == 2
    copied = cache.copy()
    assert copied == cache and copied is not cache
    copied["c"] = 3
    assert "c" not in cache
    cache.clear()
    assert not cache and len(cache) == 0
    with pytest.raises(TypeError):
        cache[[1]] = "unhashable"


def test_native_dict_copy_deepcopy_and_pickle_match():
    cache = NativeDict()
    cache[1] = ["one"]
    cache["two"] = {"nested": 2}
    shallow = copy.copy(cache)
    deep = copy.deepcopy(cache)
    restored = pickle.loads(pickle.dumps(cache))
    for clone in (shallow, deep, restored):
        assert type(clone) is type(cache)
        assert list(clone.items()) == list(cache.items())
        assert clone == cache
    assert shallow[1] is cache[1]
    assert deep[1] is not cache[1]
    assert restored[1] == cache[1] and restored[1] is not cache[1]
    shallow["three"] = 3
    assert "three" not in cache


def test_native_dict_key_cycles_are_collected():
    class Key:
        pass

    cache = NativeDict()
    key = Key()
    key.cache = cache
    cache[key] = "value"
    ref = weakref.ref(key)
    del cache, key
    gc.collect()
    assert ref() is None


def test_cache_copy_deepcopy_and_pickle_match():
    def make_lru():
        cache = LRUCache(3, ttl=60, fields=frozenset({"name"}))
        cache["a"] = ["one"]
        cache["b"] = {"two": 2}
        cache["a"]
        return cache

    def make_ruled():
        cache = RuledCache(
            {},
            CacheRule(max_entries=3, ttl=60, fields=frozenset({"name"})),
        )
        cache["a"] = ["one"]
        cache["b"] = {"two": 2}
        return cache

    for make, is_lru in ((make_lru, True), (make_ruled, False)):
        cache = make()
        expected = [(key, value) for key, value in cache.items()]
        shallow = copy.copy(cache)
        deep = copy.deepcopy(cache)
        restored = pickle.loads(pickle.dumps(cache))
        for clone in (shallow, deep, restored):
            assert type(clone) is type(cache)
            assert list(clone.items()) == expected
            assert clone == cache
            assert clone._stamps is not None
            if is_lru:
                assert clone.max_entries == 3
                assert clone.ttl == 60
                assert clone.fields == frozenset({"name"})
            else:
                assert clone._rule.max_entries == 3
                assert clone._rule.ttl == 60
                assert clone._rule.fields == frozenset({"name"})
        for (_, original), (_, copied) in zip(expected, shallow.items()):
            assert copied is original
        shallow["c"] = ["three"]
        assert shallow["c"] == ["three"]
        assert "c" not in cache
        for clone in (deep, restored):
            values = [value for _, value in clone.items()]
            assert values[0] == expected[0][1]
            assert values[0] is not expected[0][1]
            assert values[1] == expected[1][1]
            assert values[1] is not expected[1][1]
            clone["c"] = ["three"]
            clone["d"] = ["four"]
            assert "c" in clone and "d" in clone and len(clone) == 3
            assert "c" not in cache and "d" not in cache
        assert cache == {key: value for key, value in expected}


def test_cache_copies_keep_the_remaining_ttl():
    def make_lru(ttl):
        return LRUCache(3, ttl=ttl)

    def make_ruled(ttl):
        return RuledCache({}, CacheRule(max_entries=3, ttl=ttl))

    for make in (make_lru, make_ruled):
        cache = make(0.08)
        cache[1] = "a"
        time.sleep(0.045)
        clones = (
            copy.copy(cache),
            copy.deepcopy(cache),
            pickle.loads(pickle.dumps(cache)),
        )
        time.sleep(0.05)
        for clone in clones:
            assert 1 not in clone


def test_shallow_copied_ruled_cache_has_its_own_container():
    cache = RuledCache({}, CacheRule(max_entries=10, ttl=0.05))
    cache[1] = "a"
    shallow = copy.copy(cache)
    shallow[2] = "b"
    assert 2 in shallow
    assert 2 not in cache
    time.sleep(0.06)
    assert 1 not in shallow
    assert 1 not in cache


def test_ruled_cache_copy_ages_follow_keys_when_order_changes():
    class FlipOnCopy(MutableMapping):
        def __init__(self, data=None):
            self._data = dict(data or {})

        def __getitem__(self, key):
            return self._data[key]

        def __setitem__(self, key, value):
            self._data[key] = value

        def __delitem__(self, key):
            del self._data[key]

        def __iter__(self):
            return reversed(self._data)

        def __len__(self):
            return len(self._data)

        def __deepcopy__(self, memo):
            copied = type(self)()
            for key in self:
                copied[copy.deepcopy(key, memo)] = copy.deepcopy(
                    self._data[key], memo
                )
            return copied

    cache = RuledCache(
        FlipOnCopy(),
        CacheRule(max_entries=10, ttl=0.15),
    )
    cache["a"] = 1
    time.sleep(0.08)
    cache["b"] = 2
    clones = (copy.copy(cache), copy.deepcopy(cache))
    time.sleep(0.09)
    for clone in clones:
        assert "a" not in clone
        assert "b" in clone


def test_caches_without_a_ttl_do_not_keep_timestamps():
    ruled = RuledCache({}, CacheRule())
    lru = LRUCache(2)
    for cache in (ruled, lru):
        cache["a"] = 1
        assert cache._stamps is None
        del cache["a"]
        assert "a" not in cache


def test_caches_with_a_ttl_still_expire():
    ruled = RuledCache({}, CacheRule(ttl=0.01))
    lru = LRUCache(2, ttl=0.01)
    for cache in (ruled, lru):
        cache["a"] = 1
        assert cache._stamps is not None
        time.sleep(0.02)
        assert "a" not in cache


def test_member_status_is_offline_without_a_presence():
    state = _make_state()
    guild = state._get_create_guild({"id": "1", "name": "guild"})
    member = Member(
        guild=guild,
        data={
            "user": {
                "id": "2",
                "username": "someone",
                "discriminator": "0",
                "avatar": None,
            },
            "roles": [],
        },
        state=state,
    )
    assert member.status is rum.Status.offline
    assert member.raw_status == "offline"
    assert not member.is_on_mobile()


def test_member_status_follows_a_presence():
    state = _make_state()
    guild = state._get_create_guild({"id": "1", "name": "guild"})
    member = Member(
        guild=guild,
        data={
            "user": {
                "id": "2",
                "username": "someone",
                "discriminator": "0",
                "avatar": None,
            },
            "roles": [],
        },
        state=state,
    )
    member._presence_update(
        {"activities": [], "status": "online", "client_status": {"desktop": "online"}},
        {"id": "2"},
    )
    assert member.status is rum.Status.online
    assert member.desktop_status is rum.Status.online
    assert member.mobile_status is rum.Status.offline


def test_member_client_status_updates_for_platform():
    state = _make_state()
    guild = state._get_create_guild({"id": "1", "name": "guild"})
    member = Member(
        guild=guild,
        data={
            "user": {
                "id": "2",
                "username": "someone",
                "discriminator": "0",
                "avatar": None,
            },
            "roles": [],
        },
        state=state,
    )
    member.status = rum.Status.online
    member._set_client_status("vr", rum.Status.idle)
    member._set_client_status("mobile", rum.Status.dnd)
    assert member.vr_status is rum.Status.idle
    assert member.mobile_status is rum.Status.dnd
    assert member.desktop_status is rum.Status.offline
    member._set_client_status("vr", rum.Status.offline)
    assert member.vr_status is rum.Status.offline


def test_cached_user_is_handed_out_when_the_data_is_the_same():
    state = _make_state()
    payload = {"id": "2", "username": "someone", "discriminator": "0", "avatar": None}
    first = state.store_user(payload)
    second = state.store_user(dict(payload))
    assert first is second
    assert len(state._users) == 1


def test_cached_user_is_copied_when_the_data_changed():
    state = _make_state()
    payload = {"id": "2", "username": "someone", "discriminator": "0", "avatar": None}
    cached = state.store_user(payload)
    updated = state.store_user({**payload, "username": "someone else"})
    assert updated is not cached
    assert updated.name == "someone else"
    # the cached user is never made older
    assert state._users[2].name == "someone"


def test_members_with_the_same_roles_share_the_role_array():
    state = _make_state()
    guild = state._get_create_guild({"id": "1", "name": "guild"})
    payload = {
        "user": {
            "id": "2",
            "username": "someone",
            "discriminator": "0",
            "avatar": None,
        },
        "roles": ["10", "20"],
    }
    first = Member(guild=guild, data=payload, state=state)
    second = Member(guild=guild, data=payload, state=state)
    assert first._roles is second._roles
    assert list(first._roles) == [10, 20]


def test_a_member_update_shares_the_role_array_again():
    state = _make_state()
    guild = state._get_create_guild({"id": "1", "name": "guild"})
    payload = {
        "user": {
            "id": "2",
            "username": "someone",
            "discriminator": "0",
            "avatar": None,
        },
        "roles": ["10", "20"],
    }
    member = Member(guild=guild, data=payload, state=state)
    member._update(payload)
    other = Member(guild=guild, data=payload, state=state)
    assert member._roles is other._roles


GUILD_COUNT = 4
USERS_PER_GUILD = 60
ROLE_SETS = (["10"], ["10", "11"], ["12"], ["10", "12", "13"])


def _scale_state():
    events = []

    def dispatch(name, *args):
        events.append(name)

    state = ConnectionState(
        dispatch=dispatch,
        handlers={},
        hooks={},
        http=None,
        loop=None,
        intents=rum.Intents(members=True),
    )
    guilds = []
    for guild_index in range(GUILD_COUNT):
        guild = state._get_create_guild(
            {
                "id": str(100 + guild_index),
                "name": f"guild{guild_index}",
                "roles": [
                    {
                        "id": role_id,
                        "name": f"role{role_id}",
                        "permissions": "0",
                        "position": position,
                        "color": 0,
                        "hoist": False,
                        "managed": False,
                        "mentionable": False,
                        "colors": {
                            "primary_color": 0,
                            "secondary_color": 0,
                            "tertiary_color": 0,
                        },
                    }
                    for position, role_id in enumerate(("10", "11", "12", "13"))
                ],
                "channels": [],
                "members": [],
            }
        )
        state._get_guild(guild.id)
        guilds.append(guild)
    return state, guilds, events


def _member_payload(guild_id, user_id, roles):
    return {
        "guild_id": str(guild_id),
        "user": {
            "id": str(user_id),
            "username": f"user{user_id}",
            "discriminator": "0",
            "avatar": None,
        },
        "roles": roles,
        "joined_at": "2021-01-01T00:00:00.000000+00:00",
        "flags": 0,
    }


def test_cache_at_scale_across_guilds_and_updates():
    """The same users in many guilds share one user object, and the cache does
    not grow when the members are updated."""
    import tracemalloc

    state, guilds, events = _scale_state()

    tracemalloc.start()
    for guild in guilds:
        for user_index in range(USERS_PER_GUILD):
            state.parse_guild_member_add(
                _member_payload(
                    guild.id, user_index, ROLE_SETS[user_index % len(ROLE_SETS)]
                )
            )
    gc.collect()
    filled = tracemalloc.get_traced_memory()[0]

    # every user is one object, no matter how many guilds it is in
    assert len(state._users) == USERS_PER_GUILD
    for user_index in range(USERS_PER_GUILD):
        users = {guild.get_member(user_index)._user for guild in guilds}
        assert len(users) == 1

    # the members of a guild with the same roles share the role array
    guild = guilds[0]
    first = guild.get_member(0)
    other = guild.get_member(1)
    assert list(first._roles) != list(other._roles)
    assert first._roles is not other._roles
    same = [
        guild.get_member(index) for index in range(0, USERS_PER_GUILD, len(ROLE_SETS))
    ]
    assert all(member._roles is first._roles for member in same)

    # the roles of a member are the ones of its own guild
    for member_guild in guilds:
        for user_index in range(USERS_PER_GUILD):
            member = member_guild.get_member(user_index)
            assert list(member._roles) == [
                int(role_id) for role_id in ROLE_SETS[user_index % len(ROLE_SETS)]
            ]

    # updates keep the roles of the member and share the arrays again
    for guild in guilds:
        for user_index in range(USERS_PER_GUILD):
            state.parse_guild_member_update(
                _member_payload(guild.id, user_index, ["11", "13"])
            )
    gc.collect()
    updated = tracemalloc.get_traced_memory()[0]

    assert len(state._users) == USERS_PER_GUILD
    assert events.count("member_join") == GUILD_COUNT * USERS_PER_GUILD
    assert events.count("member_update") == GUILD_COUNT * USERS_PER_GUILD
    for guild in guilds:
        for user_index in range(USERS_PER_GUILD):
            member = guild.get_member(user_index)
            assert list(member._roles) == [11, 13]

    # the members leave and come back, which makes a new member object for a
    # user that is cached already
    for guild in guilds:
        for user_index in range(USERS_PER_GUILD):
            state.parse_guild_member_remove(_member_payload(guild.id, user_index, []))
            state.parse_guild_member_add(
                _member_payload(
                    guild.id, user_index, ROLE_SETS[user_index % len(ROLE_SETS)]
                )
            )
    gc.collect()
    rejoined = tracemalloc.get_traced_memory()[0]
    tracemalloc.stop()

    assert len(state._users) == USERS_PER_GUILD
    assert events.count("member_remove") == GUILD_COUNT * USERS_PER_GUILD
    for guild in guilds:
        for user_index in range(USERS_PER_GUILD):
            member = guild.get_member(user_index)
            assert list(member._roles) == [
                int(role_id) for role_id in ROLE_SETS[user_index % len(ROLE_SETS)]
            ]
            assert member._user is state._users[user_index]

    # the cache does not grow when the members come back
    assert rejoined < updated * 1.3, f"{rejoined} against {updated}"

    # the cache does not grow when the members are updated
    assert updated < filled * 1.1, f"{updated} against {filled}"


PRESENCE = {
    "activities": [{"name": "Playing a game", "type": 0, "state": "In a lobby"}],
    "status": "online",
    "client_status": {"desktop": "online"},
}


def test_members_with_the_same_presence_share_the_statuses():
    state = _make_state()
    guild = state._get_create_guild({"id": "1", "name": "guild"})
    payload = {
        "user": {
            "id": "2",
            "username": "someone",
            "discriminator": "0",
            "avatar": None,
        },
        "roles": [],
    }
    first = Member(guild=guild, data=payload, state=state)
    second = Member(guild=guild, data=payload, state=state)
    first._presence_update(PRESENCE, {"id": "2"})
    second._presence_update(PRESENCE, {"id": "2"})
    assert first._client_status is second._client_status
    assert first.status is rum.Status.online
    assert second.desktop_status is rum.Status.online


def test_changing_a_status_does_not_change_the_other_members():
    state = _make_state()
    guild = state._get_create_guild({"id": "1", "name": "guild"})
    payload = {
        "user": {
            "id": "2",
            "username": "someone",
            "discriminator": "0",
            "avatar": None,
        },
        "roles": [],
    }
    first = Member(guild=guild, data=payload, state=state)
    second = Member(guild=guild, data=payload, state=state)
    first._presence_update(PRESENCE, {"id": "2"})
    second._presence_update(PRESENCE, {"id": "2"})
    first.status = rum.Status.idle
    assert first.status is rum.Status.idle
    assert second.status is rum.Status.online


def test_role_colours_keep_both_colours():
    state = _make_state()
    guild = state._get_create_guild(
        {
            "id": "1",
            "name": "guild",
            "roles": [
                {
                    "id": "10",
                    "name": "gradient",
                    "permissions": "0",
                    "position": 1,
                    "color": 0x3498DB,
                    "hoist": False,
                    "managed": False,
                    "mentionable": False,
                    "colors": {
                        "primary_color": 0x3498DB,
                        "secondary_color": 0x2B6CB0,
                        "tertiary_color": None,
                    },
                },
                {
                    "id": "11",
                    "name": "plain",
                    "permissions": "0",
                    "position": 2,
                    "color": 0,
                    "hoist": False,
                    "managed": False,
                    "mentionable": False,
                    "colors": {
                        "primary_color": 0,
                        "secondary_color": None,
                        "tertiary_color": None,
                    },
                },
            ],
        }
    )
    gradient = guild.get_role(10)
    assert gradient.colours.primary.value == 0x3498DB
    assert gradient.colours.secondary.value == 0x2B6CB0
    assert gradient.colours.tertiary is None

    plain = guild.get_role(11)
    assert plain.colours.primary.value == 0
    assert plain.colours.secondary is None


def test_the_permission_overwrites_of_a_guild_are_shared():
    state = _make_state()
    guild = state._get_create_guild(
        {
            "id": "1",
            "name": "guild",
            "roles": [],
            "channels": [
                {
                    "id": str(10 + index),
                    "type": 0,
                    "name": f"channel{index}",
                    "position": index,
                    "parent_id": None,
                    "nsfw": False,
                    "topic": None,
                    "permission_overwrites": [
                        {"id": "1", "type": 0, "allow": "0", "deny": "0"},
                    ],
                }
                for index in range(3)
            ],
            "members": [],
        }
    )
    channels = list(guild._channels.values())
    assert len(channels) == 3
    first = channels[0]._overwrites[0]
    assert all(channel._overwrites[0] is first for channel in channels)


def test_a_rule_bounds_the_cache_of_its_kind():
    provider = rum.DefaultCacheProvider(
        rules={rum.CacheKind.MEMBER: rum.CacheRule(max_entries=2, ttl=60)}
    )
    cache = provider.create_guild_member_cache(None)
    cache[1] = "a"
    cache[2] = "b"
    cache[3] = "c"
    assert len(cache) == 2
    assert 1 not in cache


def test_a_bounded_cache_can_be_iterated():
    provider = rum.DefaultCacheProvider(
        rules={rum.CacheKind.MEMBER: rum.CacheRule(max_entries=2)}
    )
    cache = provider.create_guild_member_cache(None)
    cache[1] = "a"
    cache[2] = "b"
    # reading an entry must not break the views built on top of the cache
    assert sorted(cache.keys()) == [1, 2]
    assert list(cache.values()) == ["a", "b"]
    assert list(cache.items()) == [(1, "a"), (2, "b")]


def test_a_disabled_policy_caches_nothing():
    provider = rum.DefaultCacheProvider(
        rules={rum.CacheKind.MEMBER: rum.CacheRule(enabled=False)}
    )
    cache = provider.create_guild_member_cache(None)
    cache[1] = "a"
    assert len(cache) == 0


def test_an_entry_expires_after_its_time_to_live():
    provider = rum.DefaultCacheProvider(
        rules={rum.CacheKind.MEMBER: rum.CacheRule(max_entries=10, ttl=0.01)}
    )
    cache = provider.create_guild_member_cache(None)
    cache[1] = "a"
    time.sleep(0.05)
    assert 1 not in cache


def test_a_rule_keeps_only_the_fields_it_names():
    class Thing:
        __slots__ = ("id", "name", "topic")

        def __init__(self):
            self.id = 1
            self.name = "name"
            self.topic = "topic"

    thing = Thing()
    rum.trim_fields(thing, frozenset({"name"}))
    assert thing.name == "name"
    assert thing.topic is None
    assert thing.id == 1


def test_a_custom_container_keeps_the_rule():
    provider = rum.DefaultCacheProvider(
        rules={rum.CacheKind.MEMBER: rum.CacheRule(max_entries=2, ttl=60)}
    )

    class MyContainer(dict):
        pass

    container = MyContainer()
    cache = provider.cache_for(rum.CacheKind.MEMBER, container)
    cache[1] = "a"
    cache[2] = "b"
    cache[3] = "c"
    # the entries live in the container that was given
    assert len(container) == 2
    # and the rule of the kind still applies
    assert 1 not in cache


def test_caches_keep_insertion_order_and_mapping_operations():
    lru = LRUCache(4)
    lru.update([("a", 1), ("b", 2)], c=3)
    assert list(lru.items()) == [("a", 1), ("b", 2), ("c", 3)]
    assert lru.setdefault("b", 9) == 2
    assert lru.setdefault("d", 4) == 4
    assert list(lru.keys()) == ["a", "c", "b", "d"]
    assert lru.pop("a") == 1
    assert lru.pop("missing", None) is None
    assert lru.popitem() == ("c", 3)
    assert lru == {"b": 2, "d": 4}
    assert list(lru.values()) == [2, 4]
    lru.clear()
    assert not lru
    assert len(lru) == 0

    ruled = RuledCache({}, CacheRule(max_entries=4))
    ruled.update([("a", 1), ("b", 2)], c=3)
    assert list(ruled.items()) == [("a", 1), ("b", 2), ("c", 3)]
    assert ruled.setdefault("b", 9) == 2
    assert ruled.setdefault("d", 4) == 4
    assert list(ruled.keys()) == ["a", "b", "c", "d"]
    assert ruled.pop("a") == 1
    assert ruled.pop("missing", None) is None
    assert ruled.popitem() == ("b", 2)
    assert ruled == {"c": 3, "d": 4}
    assert list(ruled.values()) == [3, 4]
    ruled.clear()
    assert not ruled
    assert len(ruled) == 0


def test_caches_accept_other_hashable_keys():
    for cache in (LRUCache(4), RuledCache({}, CacheRule(max_entries=4))):
        cache[(1, 2)] = "tuple"
        cache["text"] = "string"
        assert cache[(1, 2)] == "tuple"
        assert cache["text"] == "string"
        assert list(cache) == [(1, 2), "text"]
        with pytest.raises(TypeError):
            cache[[1]] = "unhashable"


def test_cache_cycles_are_collected():
    class Holder:
        pass

    lru = LRUCache(4)
    held = Holder()
    held.cache = lru
    lru[1] = held
    lru_ref = weakref.ref(held)

    ruled = RuledCache({}, CacheRule(max_entries=4))
    held2 = Holder()
    held2.cache = ruled
    ruled[1] = held2
    ruled_ref = weakref.ref(held2)

    del lru, held, ruled, held2
    gc.collect()
    assert lru_ref() is None
    assert ruled_ref() is None


def test_lru_cache_grows_and_evicts_many_entries():
    cache = LRUCache(1000)
    for i in range(2000):
        cache[i] = i
    assert len(cache) == 1000
    assert list(cache.keys()) == list(range(1000, 2000))
    for i in range(1000, 2000):
        assert cache[i] == i
    for i in range(1000, 2000):
        del cache[i]
    assert len(cache) == 0
    cache[0] = "zero"
    assert cache[0] == "zero"


def test_cache_rules_trim_fields():
    class Thing:
        __slots__ = ("id", "name", "topic")

        def __init__(self):
            self.id = 1
            self.name = "name"
            self.topic = "topic"

    lru = LRUCache(2, fields=frozenset({"name"}))
    thing = Thing()
    lru[1] = thing
    assert (thing.id, thing.name, thing.topic) == (1, "name", None)

    ruled = RuledCache({}, CacheRule(fields=frozenset({"name"})))
    thing = Thing()
    ruled[1] = thing
    assert (thing.id, thing.name, thing.topic) == (1, "name", None)


def test_cache_keys_follow_python_equality():
    for cache in (LRUCache(8), RuledCache({}, CacheRule(max_entries=8))):
        cache[1] = "int"
        assert cache[1.0] == "int"
        assert cache[True] == "int"
        cache[1.0] = "float"
        assert cache[1] == "float"
        assert list(cache) == [1]
        cache[2.5] = "float-key"
        assert cache[2.5] == "float-key"
        assert cache.get(2.5) == "float-key"
        assert 2.5 in cache
        del cache[2.5]
        assert 2.5 not in cache

    for cache in (LRUCache(8), RuledCache({}, CacheRule(max_entries=8))):
        cache[True] = "bool"
        assert list(cache) == [True]
        assert cache[1] == "bool"
        assert cache[1.0] == "bool"
        cache[1] = "int"
        assert list(cache) == [True]
        assert cache[True] == "int"


def test_cache_views_reflect_changes():
    for cache in (LRUCache(8), RuledCache({}, CacheRule(max_entries=8))):
        cache[1] = "a"
        keys = cache.keys()
        values = cache.values()
        items = cache.items()
        assert keys == {1}
        assert list(values) == ["a"]
        assert list(items) == [(1, "a")]
        cache[2] = "b"
        assert set(keys) == {1, 2}
        assert set(values) == {"a", "b"}
        assert set(items) == {(1, "a"), (2, "b")}


def test_cache_update_accepts_iterable_pairs():
    for cache in (LRUCache(8), RuledCache({}, CacheRule(max_entries=8))):
        cache.update([iter([3, 4]), (5, 6)])
        assert cache[3] == 4
        assert cache[5] == 6
        with pytest.raises(ValueError):
            cache.update([(1, 2, 3)])
        with pytest.raises(ValueError):
            cache.update([(1,)])


def test_lru_cache_attributes_are_writable():
    cache = LRUCache(2)
    cache.max_entries = 1
    cache[1] = "a"
    cache[2] = "b"
    assert len(cache) == 1
    assert 1 not in cache

    class Thing:
        __slots__ = ("id", "name", "topic")

        def __init__(self):
            self.id = 1
            self.name = "name"
            self.topic = "topic"

    cache.fields = frozenset({"name"})
    thing = Thing()
    cache[3] = thing
    assert (thing.id, thing.name, thing.topic) == (1, "name", None)
    cache.fields = None
    thing = Thing()
    cache[4] = thing
    assert thing.topic == "topic"


def test_ruled_cache_ttl_stamps_are_cleaned():
    cache = RuledCache({}, CacheRule(ttl=0.01))
    cache[1] = "a"
    assert len(cache._stamps) == 1
    del cache[1]
    assert len(cache._stamps) == 0
    cache[2] = "b"
    time.sleep(0.05)
    assert 2 not in cache
    assert len(cache._stamps) == 0


def test_cached_message_does_not_keep_the_raw_payload():
    class Payload(dict):
        pass

    state = _make_state()
    state._get_create_guild(
        {
            "id": "1",
            "name": "guild",
            "channels": [
                {
                    "id": "2",
                    "type": 0,
                    "name": "general",
                    "position": 0,
                    "parent_id": None,
                    "nsfw": False,
                    "topic": None,
                    "permission_overwrites": [],
                }
            ],
        }
    )
    payload = Payload(
        {
            "id": "3",
            "channel_id": "2",
            "guild_id": "1",
            "author": {
                "id": "4",
                "username": "someone",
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
            "mention_channels": [],
            "attachments": [],
            "embeds": [],
            "reactions": [],
            "pinned": False,
            "type": 0,
            "flags": 0,
            "referenced_message": None,
        }
    )
    ref = weakref.ref(payload)
    state.parse_message_create(payload)
    del payload
    gc.collect()
    assert ref() is None


def test_message_cache_evicts_and_looks_up_by_id():
    provider = rum.DefaultCacheProvider(max_messages=3)
    cache = provider.create_message_cache()
    assert cache is not None
    assert cache.maxlen == 3

    class Message:
        def __init__(self, message_id: int) -> None:
            self.id = message_id

        def __eq__(self, other: object) -> bool:
            return isinstance(other, Message) and other.id == self.id

    messages = [Message(index) for index in range(5)]
    for message in messages:
        cache.append(message)

    assert len(cache) == 3
    assert list(cache) == [messages[2], messages[3], messages[4]]
    assert list(reversed(cache)) == [messages[4], messages[3], messages[2]]

    if rum.cache._native is not None:
        assert isinstance(cache, rum.cache.MessageCache)
        assert cache.get(4) is messages[4]
        assert cache.get(0) is None
        assert cache.get(None) is None
        assert messages[3] in cache
        assert messages[0] not in cache
        assert None not in cache
        with pytest.raises(ValueError):
            cache.remove(None)
        with pytest.raises(TypeError):
            cache.append(None)
        no_id = SimpleNamespace(id=None)
        assert no_id not in cache
        with pytest.raises(ValueError):
            cache.remove(no_id)
        with pytest.raises(TypeError):
            cache.append(no_id)

    cache.remove(messages[4])
    assert list(cache) == [messages[2], messages[3]]
    with pytest.raises(ValueError):
        cache.remove(messages[4])

    if rum.cache._native is not None:
        copied = cache.copy()
        assert list(copied) == list(cache)
        copied.append(messages[4])
        assert messages[4] not in cache

    cleared = provider.clear_message_cache(cache)
    assert cleared is not None
    assert cleared.maxlen == 3
    assert len(cleared) == 0
    cache.clear()
    assert not cache


def test_get_message_handles_missing_id():
    state = _make_state()
    assert state._get_message(None) is None

    message = SimpleNamespace(id=123)
    state._messages.append(message)
    assert state._get_message(123) is message
    assert state._get_message(None) is None


def test_state_lookups_handle_none_ids():
    state = _make_state()
    assert state._get_voice_client(None) is None
    assert state.get_user(None) is None
    assert state._get_guild(None) is None
    assert state.get_emoji(None) is None
    assert state.get_sticker(None) is None
    assert state.get_poll(None) is None
    assert state._get_private_channel(None) is None
    assert state._get_private_channel_by_user(None) is None
    assert state._get_message(None) is None
    assert state.get_channel(None) is None
    assert state._get_sound(None) is None


def test_auto_mod_action_execution_without_message_id():
    state = _make_state()
    state._messages.append(SimpleNamespace(id=123))
    event = AutoModActionExecutionEvent(
        state,
        {
            "guild_id": "1",
            "action": {"type": 1, "metadata": {}},
            "rule_id": "2",
            "rule_trigger_type": 1,
            "user_id": "3",
            "content": "bad",
            "matched_keyword": "bad",
        },
    )
    assert event.message_id is None
    assert event.message is None
    assert event.alert_system_message_id is None
    assert event.alert_system_message is None


def test_trim_fields_keeps_named_and_private_fields():
    class Thing:
        __slots__ = ("id", "name", "topic", "_private")

        def __init__(self) -> None:
            self.id = 1
            self.name = "name"
            self.topic = "topic"
            self._private = "private"

    thing = Thing()
    rum.trim_fields(thing, frozenset({"name"}))
    assert thing.id == 1
    assert thing.name == "name"
    assert thing.topic is None
    assert thing._private == "private"

    class NoSlots:
        pass

    value = NoSlots()
    value.name = "kept"
    rum.trim_fields(value, frozenset())
    assert value.name == "kept"


def test_total_member_cache_is_bounded_across_guilds():
    provider = rum.DefaultCacheProvider(max_members=3, max_total_members=5)
    first = provider.create_guild_member_cache(SimpleNamespace(id=1))
    second = provider.create_guild_member_cache(SimpleNamespace(id=2))

    for member_id in range(3):
        first[member_id] = f"a{member_id}"
    for member_id in range(3):
        second[member_id] = f"b{member_id}"

    assert len(first) == 2
    assert len(second) == 3
    assert len(first) + len(second) == 5
    assert list(first) == [1, 2]
    assert list(second) == [0, 1, 2]


def test_total_member_cache_keeps_the_per_guild_limit():
    provider = rum.DefaultCacheProvider(max_members=2, max_total_members=10)
    cache = provider.create_guild_member_cache(SimpleNamespace(id=1))
    for member_id in range(4):
        cache[member_id] = member_id

    assert list(cache) == [2, 3]


def test_total_member_cache_releases_a_removed_guild():
    provider = rum.DefaultCacheProvider(max_total_members=5)
    cache = provider.create_guild_member_cache(SimpleNamespace(id=1))
    cache[1] = "member"
    other = provider.create_guild_member_cache(SimpleNamespace(id=2))
    other[2] = "member"

    del cache
    gc.collect()

    assert len(other) == 1
    assert len(provider.create_guild_member_cache(SimpleNamespace(id=1))) == 0


def test_total_member_cache_applies_ttl_and_fields():
    provider = rum.DefaultCacheProvider(
        max_total_members=5,
        rules={
            rum.CacheKind.MEMBER: rum.CacheRule(
                ttl=0.01, fields=frozenset({"name"})
            )
        },
    )
    cache = provider.create_guild_member_cache(SimpleNamespace(id=1))

    class Thing:
        __slots__ = ("id", "name", "topic")

        def __init__(self) -> None:
            self.id = 1
            self.name = "kept"
            self.topic = "dropped"

    value = Thing()
    cache[1] = value
    assert value.name == "kept"
    assert value.topic is None
    time.sleep(0.05)
    assert len(cache) == 0
