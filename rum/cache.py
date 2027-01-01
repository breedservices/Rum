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
"""

from __future__ import annotations

import copy
import os
import time
from collections import OrderedDict, deque
from collections.abc import (
    ItemsView,
    Iterator,
    KeysView,
    Mapping,
    MutableMapping,
    ValuesView,
)
import weakref
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

if os.environ.get("RUM_PURE"):
    _native = None
else:
    try:
        from . import _native
    except ImportError:  # pragma: no cover - the extension is optional
        _native = None

if TYPE_CHECKING:
    from .message import Message
    from .state import ConnectionState
    from .ui.modal import ModalStore
    from .ui.view import ViewStore

__all__ = (
    "CacheKind",
    "CacheProvider",
    "CacheRule",
    "DefaultCacheProvider",
    "LRUCache",
    "MessageCache",
    "NativeDict",
    "NativeMap",
    "NullCache",
    "RuledCache",
    "trim_fields",
)


class NullCache(MutableMapping):
    """A mapping that keeps nothing, for the kinds that are not cached."""

    __slots__ = ()

    def __getitem__(self, key: Any) -> Any:
        raise KeyError(key)

    def __setitem__(self, key: Any, value: Any) -> None:
        return None

    def __delitem__(self, key: Any) -> None:
        raise KeyError(key)

    def __iter__(self) -> Iterator[Any]:
        return iter(())

    def __len__(self) -> int:
        return 0


class CacheKind(Enum):
    """The kinds of things the cache holds.

    Every kind has its own rule, so a bot can cache the members of one guild
    and no presences at all.
    """

    CHANNEL = "channel"
    EMOJI = "emoji"
    GUILD = "guild"
    MEMBER = "member"
    MESSAGE = "message"
    PRESENCE = "presence"
    ROLE = "role"
    SCHEDULED_EVENT = "scheduled_event"
    SOUNDBOARD_SOUND = "soundboard_sound"
    STAGE_INSTANCE = "stage_instance"
    STICKER = "sticker"
    USER = "user"
    VOICE_STATE = "voice_state"


#: The fields that are always kept, because they say what an object is and
#: where it belongs.
KEPT_FIELDS = frozenset(
    {"id", "type", "guild_id", "channel_id", "user", "user_id", "guild", "owner_id"}
)


@dataclass(frozen=True)
class CacheRule:
    """How one kind of thing is cached.

    Parameters
    ----------
    enabled: :class:`bool`
        Whether the kind is cached at all.
    max_entries: :class:`int` | :obj:`None`
        How many entries are kept. The least recently used ones are dropped
        beyond that.
    ttl: :class:`float` | :obj:`None`
        How long an entry lives, in seconds. It is dropped when it is read
        after that.
    fields: :class:`frozenset`[:class:`str`] | :obj:`None`
        The fields to keep. Every other field is dropped when the entry is
        cached, so the cache only holds what the bot reads.
    """

    enabled: bool = True
    max_entries: int | None = None
    ttl: float | None = None
    fields: frozenset[str] | None = None


def trim_fields(value: Any, fields: frozenset[str]) -> None:
    """Drops every field of a cached object that the rule does not keep.

    The fields that say what an object is and where it belongs are always
    kept, and the private fields of the model are left alone.
    """
    if _native is not None:
        _native.trim_fields(value, fields)
        return
    kept = fields | KEPT_FIELDS
    for name in getattr(type(value), "__slots__", ()):
        if name.startswith("_") or name in kept:
            continue
        try:
            setattr(value, name, None)
        except AttributeError:
            pass


def _stamp_ages_for(stamps: dict[Any, float] | None) -> dict[Any, float] | None:
    if stamps is None:
        return None
    now = time.monotonic()
    return {key: max(0.0, now - stamp) for key, stamp in stamps.items()}


def _restore_ages_in(
    stamps: dict[Any, float] | None, ages: list[tuple[Any, float]]
) -> None:
    if stamps is None:
        return
    now = time.monotonic()
    for key, age in ages:
        stamps[key] = now - max(0.0, age)


def _copy_container(container: MutableMapping[Any, Any]) -> MutableMapping[Any, Any]:
    if isinstance(container, dict):
        return copy.copy(container)
    copier = getattr(container, "copy", None)
    if callable(copier):
        copied = copier()
        if copied is not container:
            return copied
    try:
        copied = type(container)()
    except TypeError:
        return copy.copy(container)
    entries = list(container.items())
    for key, value in entries:
        copied[key] = value
    if list(copied) != list(container):
        copied.clear()
        for key, value in reversed(entries):
            copied[key] = value
    return copied


class _PureRuledCache(MutableMapping):
    __slots__ = ("_container", "_rule", "_stamps")

    def __init__(
        self, container: MutableMapping[Any, Any], rule: CacheRule | None = None
    ) -> None:
        self._container = container
        self._rule = rule or CacheRule()
        self._stamps: dict[Any, float] | None = (
            {} if self._rule.ttl is not None else None
        )

    def __getitem__(self, key: Any) -> Any:
        value = self._container[key]
        if self._expired(key):
            del self._container[key]
            self._forget(key)
            raise KeyError(key)
        return value

    def __setitem__(self, key: Any, value: Any) -> None:
        if self._rule.fields is not None:
            trim_fields(value, self._rule.fields)
        self._container[key] = value
        if self._stamps is not None:
            self._stamps[key] = time.monotonic()
        if self._rule.max_entries is not None:
            while len(self._container) > self._rule.max_entries:
                oldest = next(iter(self._container))
                del self._container[oldest]
                self._forget(oldest)

    def __delitem__(self, key: Any) -> None:
        del self._container[key]
        self._forget(key)

    def _forget(self, key: Any) -> None:
        if self._stamps is not None:
            self._stamps.pop(key, None)

    def _stamp_ages(self) -> dict[Any, float] | None:
        return _stamp_ages_for(self._stamps)

    def _restore_stamp_ages(self, ages: list[tuple[Any, float]]) -> None:
        _restore_ages_in(self._stamps, ages)

    def _restore_state(self, container: MutableMapping[Any, Any]) -> None:
        self._container = container

    def __iter__(self) -> Iterator[Any]:
        # A read may drop an expired entry from the container, so the keys are
        # copied before they are read.
        for key in list(self._container):
            if self._expired(key):
                del self._container[key]
                self._forget(key)
                continue
            yield key

    def __len__(self) -> int:
        return len(self._container)

    def _expired(self, key: Any) -> bool:
        if self._stamps is None or self._rule.ttl is None:
            return False
        stamp = self._stamps.get(key)
        if stamp is None:
            return False
        return time.monotonic() - stamp > self._rule.ttl

    def __repr__(self) -> str:
        return f"<RuledCache entries={len(self._container)}>"


class _PureLRUCache(MutableMapping):
    __slots__ = ("_data", "_stamps", "fields", "max_entries", "ttl")

    def __init__(
        self,
        max_entries: int,
        *,
        ttl: float | None = None,
        fields: frozenset[str] | None = None,
    ) -> None:
        self.max_entries = max_entries
        self.ttl = ttl
        self.fields = fields
        self._data: OrderedDict[Any, Any] = OrderedDict()
        self._stamps: dict[Any, float] | None = {} if ttl is not None else None

    def __getitem__(self, key: Any) -> Any:
        value = self._data[key]
        if self._expired(key):
            del self._data[key]
            self._forget(key)
            raise KeyError(key)
        self._data.move_to_end(key)
        return value

    def __setitem__(self, key: Any, value: Any) -> None:
        if self.fields is not None:
            trim_fields(value, self.fields)
        self._data[key] = value
        self._data.move_to_end(key)
        if self._stamps is not None:
            self._stamps[key] = time.monotonic()
        while len(self._data) > self.max_entries:
            evicted, _ = self._data.popitem(last=False)
            self._forget(evicted)

    def __delitem__(self, key: Any) -> None:
        del self._data[key]
        self._forget(key)

    def _forget(self, key: Any) -> None:
        if self._stamps is not None:
            self._stamps.pop(key, None)

    def _stamp_ages(self) -> dict[Any, float] | None:
        return _stamp_ages_for(self._stamps)

    def _restore_stamp_ages(self, ages: list[tuple[Any, float]]) -> None:
        _restore_ages_in(self._stamps, ages)

    def __iter__(self) -> Iterator[Any]:
        # Iterating a mapping reads every key, and reading promotes it, so the
        # keys are copied first. Expired entries are dropped on the way out.
        for key in list(self._data):
            if self._expired(key):
                del self._data[key]
                self._forget(key)
                continue
            yield key

    def __len__(self) -> int:
        return len(self._data)

    def _expired(self, key: Any) -> bool:
        if self._stamps is None or self.ttl is None:
            return False
        stamp = self._stamps.get(key)
        if stamp is None:
            return False
        return time.monotonic() - stamp > self.ttl

    def __repr__(self) -> str:
        return f"<LRUCache max_entries={self.max_entries} entries={len(self)}>"


if _native is not None:
    _BaseLRUCache = _native.LRUCache
    _BaseRuledCache = _native.RuledCache
    _NativeMessageCache = _native.MessageCache

    class NativeDict(_native.NativeDict):  # type: ignore[misc,valid-type]
        """An unbounded mapping with inline integer keys.

        It behaves like a plain dictionary and keeps insertion order, but
        stores integer keys in native memory, which uses much less memory than
        a ``dict``. It is used for the caches that keep every entry.
        """

        __slots__ = ()

        def keys(self) -> KeysView[Any]:
            return KeysView(self)

        def values(self) -> ValuesView[Any]:
            return ValuesView(self)

        def items(self) -> ItemsView[Any, Any]:
            return ItemsView(self)

        def copy(self):
            copied = type(self)()
            copied.update(self.items())
            return copied

        def __copy__(self):
            copied = type(self)()
            copied.update(self.items())
            return copied

        def __deepcopy__(self, memo):
            copied = type(self)()
            memo[id(self)] = copied
            for key, value in self.items():
                copied[copy.deepcopy(key, memo)] = copy.deepcopy(value, memo)
            return copied

        def __reduce__(self):
            return (type(self), (), {"entries": list(self.items())})

        def __setstate__(self, state):
            self.update(state["entries"])

else:  # pragma: no cover - depends on the compiled extension
    _BaseLRUCache = _PureLRUCache
    _BaseRuledCache = _PureRuledCache
    _NativeMessageCache = None
    NativeDict = dict  # type: ignore[misc,assignment]


# NativeMap is kept as an alias for dict so existing imports keep working.
NativeMap = dict  # type: ignore[misc,assignment]


def _new_ruled_cache(cls: Any, rule: CacheRule) -> Any:
    return cls({}, rule)


def _new_lru_cache(cls: Any, capacity: int, ttl: float | None) -> Any:
    return cls(capacity, ttl=ttl)


class RuledCache(_BaseRuledCache):  # type: ignore[misc,valid-type]
    """A container that applies the rule of its kind.

    It wraps any mapping, so the entries can live in a database or in Redis
    while the rule of the kind still applies.

    Parameters
    ----------
    container: :class:`MutableMapping`
        Where the entries are kept.
    rule: :class:`CacheRule`
        The rule of the kind.
    """

    __slots__ = ()

    def keys(self) -> KeysView[Any]:
        return KeysView(self)

    def values(self) -> ValuesView[Any]:
        return ValuesView(self)

    def items(self) -> ItemsView[Any, Any]:
        return ItemsView(self)

    def __copy__(self):
        # Drop expired entries first, like a read would.
        _ = list(self)
        container = self._container
        ages = self._stamp_ages()
        copied_container = _copy_container(container)
        copied = _new_ruled_cache(type(self), self._rule)
        copied._restore_state(copied_container)
        if ages is not None:
            pairs = []
            for key in copied_container:
                age = ages.get(key)
                if age is not None:
                    pairs.append((key, age))
            if pairs:
                copied._restore_stamp_ages(pairs)
        return copied

    def __reduce__(self):
        # Drop expired entries first, like a read would.
        _ = list(self)
        container = self._container
        ages = self._stamp_ages()
        pairs = []
        if ages is not None:
            for key in container:
                age = ages.get(key)
                if age is not None:
                    pairs.append((key, age))
        state = {"container": container, "ages": pairs}
        return (_new_ruled_cache, (type(self), self._rule), state)

    def __setstate__(self, state):
        self._restore_state(state["container"])
        if state["ages"]:
            self._restore_stamp_ages(state["ages"])


class LRUCache(_BaseLRUCache):  # type: ignore[misc,valid-type]
    """A mapping that drops the least recently used entries beyond a limit.

    The library uses it for the caches that would otherwise grow for as long
    as the bot runs, like the user cache of a bot in many guilds. It also
    applies the rule of its kind: the entries expire after the time to live
    and only the fields of the rule are kept.

    Parameters
    ----------
    max_entries: :class:`int`
        How many entries to keep.
    ttl: :class:`float` | :obj:`None`
        How long an entry lives, in seconds.
    fields: :class:`frozenset`[:class:`str`] | :obj:`None`
        The fields to keep on the entries.
    """

    __slots__ = ()

    def keys(self) -> KeysView[Any]:
        return KeysView(self)

    def values(self) -> ValuesView[Any]:
        return ValuesView(self)

    def items(self) -> ItemsView[Any, Any]:
        return ItemsView(self)

    def __reduce__(self):
        entries = list(self.items())
        ages = self._stamp_ages()
        state = {
            "max_entries": self.max_entries,
            "ttl": self.ttl,
            "fields": self.fields,
            "entries": [
                (key, value, None if ages is None else ages.get(key))
                for key, value in entries
            ],
        }
        capacity = max(len(entries), self.max_entries)
        build_ttl = self.ttl
        if ages is None:
            build_ttl = None
        elif self.ttl is None:
            build_ttl = 0.0
        return (_new_lru_cache, (type(self), capacity, build_ttl), state)

    def __setstate__(self, state):
        entries = state["entries"]
        for key, value, _age in entries:
            self[key] = value
        self.max_entries = state["max_entries"]
        self.ttl = state["ttl"]
        self.fields = state["fields"]
        ages = [
            (key, age) for key, _value, age in entries if age is not None
        ]
        if ages:
            self._restore_stamp_ages(ages)


class _SharedMemberCache(MutableMapping[int, Any]):
    __slots__ = ("_store", "_guild_id", "__weakref__")

    def __init__(self, store: _SharedMemberStore, guild_id: int) -> None:
        self._store = store
        self._guild_id = guild_id

    def __getitem__(self, key: int) -> Any:
        return self._store.get(self._guild_id, key)

    def __setitem__(self, key: int, value: Any) -> None:
        self._store.set(self._guild_id, key, value)

    def __delitem__(self, key: int) -> None:
        self._store.delete(self._guild_id, key)

    def __iter__(self) -> Iterator[int]:
        return self._store.iter_keys(self._guild_id)

    def __len__(self) -> int:
        return self._store.length(self._guild_id)

    def __repr__(self) -> str:
        return f"<_SharedMemberCache guild_id={self._guild_id} entries={len(self)}>"


class _SharedMemberStore:
    __slots__ = (
        "_entries",
        "_guild_orders",
        "_stamps",
        "_views",
        "_max_total",
        "_max_per_guild",
        "_ttl",
        "_fields",
    )

    def __init__(
        self,
        *,
        max_total: int,
        max_per_guild: int | None,
        ttl: float | None,
        fields: frozenset[str] | None,
    ) -> None:
        self._entries: OrderedDict[tuple[int, int], Any] = OrderedDict()
        self._guild_orders: dict[int, OrderedDict[int, None]] = {}
        self._stamps: dict[tuple[int, int], float] | None = (
            {} if ttl is not None else None
        )
        self._views: weakref.WeakValueDictionary[int, _SharedMemberCache] = (
            weakref.WeakValueDictionary()
        )
        self._max_total = max_total
        self._max_per_guild = max_per_guild
        self._ttl = ttl
        self._fields = fields

    def view(self, guild_id: int) -> _SharedMemberCache:
        cache = self._views.get(guild_id)
        if cache is None:
            cache = _SharedMemberCache(self, guild_id)
            self._views[guild_id] = cache
            weakref.finalize(cache, self._drop_guild, guild_id)
        return cache

    def _drop_guild(self, guild_id: int) -> None:
        order = self._guild_orders.pop(guild_id, None)
        if not order:
            return
        for key in order:
            composite = (guild_id, key)
            self._entries.pop(composite, None)
            if self._stamps is not None:
                self._stamps.pop(composite, None)

    def _remove(self, guild_id: int, key: int) -> None:
        composite = (guild_id, key)
        self._entries.pop(composite, None)
        order = self._guild_orders.get(guild_id)
        if order is not None:
            order.pop(key, None)
            if not order:
                self._guild_orders.pop(guild_id, None)
        if self._stamps is not None:
            self._stamps.pop(composite, None)

    def _expire(self, guild_id: int, key: int) -> bool:
        if self._ttl is None or self._stamps is None:
            return False
        composite = (guild_id, key)
        stamp = self._stamps.get(composite)
        if stamp is not None and time.monotonic() - stamp > self._ttl:
            self._remove(guild_id, key)
            return True
        return False

    def _expire_guild(self, guild_id: int) -> None:
        order = self._guild_orders.get(guild_id)
        if order is None or self._ttl is None:
            return
        for key in list(order):
            self._expire(guild_id, key)

    def get(self, guild_id: int, key: int) -> Any:
        if self._expire(guild_id, key):
            raise KeyError(key)
        composite = (guild_id, key)
        try:
            value = self._entries[composite]
        except KeyError:
            raise KeyError(key) from None
        self._entries.move_to_end(composite)
        order = self._guild_orders.get(guild_id)
        if order is not None:
            order.move_to_end(key)
        return value

    def set(self, guild_id: int, key: int, value: Any) -> None:
        if self._fields is not None:
            trim_fields(value, self._fields)
        composite = (guild_id, key)
        self._entries[composite] = value
        self._entries.move_to_end(composite)
        order = self._guild_orders.setdefault(guild_id, OrderedDict())
        order[key] = None
        order.move_to_end(key)
        if self._stamps is not None:
            self._stamps[composite] = time.monotonic()
        if self._max_per_guild is not None:
            while len(order) > self._max_per_guild:
                evicted, _ = order.popitem(last=False)
                self._remove(guild_id, evicted)
        while len(self._entries) > self._max_total:
            evicted_composite, _ = self._entries.popitem(last=False)
            evicted_guild, evicted_key = evicted_composite
            evicted_order = self._guild_orders.get(evicted_guild)
            if evicted_order is not None:
                evicted_order.pop(evicted_key, None)
                if not evicted_order:
                    self._guild_orders.pop(evicted_guild, None)
            if self._stamps is not None:
                self._stamps.pop(evicted_composite, None)

    def delete(self, guild_id: int, key: int) -> None:
        self._expire(guild_id, key)
        composite = (guild_id, key)
        if composite not in self._entries:
            raise KeyError(key)
        self._remove(guild_id, key)

    def iter_keys(self, guild_id: int) -> Iterator[int]:
        self._expire_guild(guild_id)
        order = self._guild_orders.get(guild_id)
        if order is None:
            return iter(())
        return iter(list(order))

    def length(self, guild_id: int) -> int:
        self._expire_guild(guild_id)
        order = self._guild_orders.get(guild_id)
        return len(order) if order is not None else 0


@runtime_checkable
class MessageCache(Protocol):
    """Protocol for the global message cache used by :class:`~discord.state.ConnectionState`.

    The default implementation is a :class:`collections.deque` with a ``maxlen``.
    Custom implementations should support the operations used by the library.
    """

    def append(self, message: Message, /) -> Any: ...
    def remove(self, message: Message, /) -> Any: ...
    def __iter__(self): ...
    def __reversed__(self): ...
    def __len__(self) -> int: ...
    def __bool__(self) -> bool: ...
    def clear(self) -> Any: ...


class DefaultCacheProvider:
    """Default cache backend provider.

    This provider creates the same in-memory cache objects that rum uses by
    default. Subclass this and override methods to customize specific caches.

    All mapping caches should behave like mutable mappings (``dict``-like) and
    implement at least ``__getitem__``, ``__setitem__``, ``__delitem__``,
    ``__iter__``, ``__len__``, ``get``, ``pop``, ``values``, ``items``, and
    ``__contains__`` as needed by the library.

    Parameters
    ----------
    max_messages: Optional[:class:`int`]
        Maximum number of messages to keep in the default message cache. ``None``
        disables the message cache. Defaults to ``1000`` to match library
        behavior when not specified by the client.
    max_users: Optional[:class:`int`]
        Maximum number of users to keep. The least recently used users are
        dropped beyond that. ``None`` keeps every user, which is the default.
    max_members: Optional[:class:`int`]
        Maximum number of members to keep per guild. The least recently used
        members are dropped beyond that. ``None`` keeps every member, which is
        the default.
    max_total_members: Optional[:class:`int`]
        Maximum number of members to keep across all guilds. The least recently
        used cached member across every guild is dropped beyond that. ``None``
        applies only the per-guild limit, which is the default.
    max_polls: Optional[:class:`int`]
        Maximum number of polls to keep. Polls hold a reference to their message,
        so they are dropped least-recently-used beyond that. ``None`` keeps every
        poll. Defaults to ``1000``.

    Attributes
    ----------
    state: Optional[:class:`~discord.state.ConnectionState`]
        The connection state the provider is attached to. The library sets this
        before it creates any cache, so implementations can use it to rebuild
        Discord objects when loading a cache from an external store.
    keeps_object_references: :class:`bool`
        Whether the caches keep a reference to the Discord objects they store.
        rum evicts a user from the user cache when the :class:`~discord.User`
        object is garbage collected. A cache that does not hold on to the
        objects, such as one backed by an external store, would lose its
        entries straight away, so set this to ``False`` for those. Defaults
        to ``True``.
    """

    def __init__(
        self,
        *,
        max_messages: int | None = 1000,
        max_users: int | None = None,
        max_members: int | None = None,
        max_total_members: int | None = None,
        max_polls: int | None = 1000,
        rules: Mapping[CacheKind, CacheRule] | None = None,
    ) -> None:
        self.max_messages = max_messages
        self.max_users = max_users
        self.max_members = max_members
        self.max_total_members = max_total_members
        self.max_polls = max_polls
        self.rules: dict[CacheKind, CacheRule] = dict(rules or {})
        self.state: ConnectionState | None = None
        self.keeps_object_references: bool = True
        self._shared_member_store: _SharedMemberStore | None = None

    def rule_for(self, kind: CacheKind) -> CacheRule:
        """Returns the rule of a kind."""
        return self.rules.get(kind, CacheRule())

    def cache_for(
        self,
        kind: CacheKind,
        container: MutableMapping[Any, Any] | None = None,
        *,
        max_entries: int | None = None,
    ) -> MutableMapping[Any, Any]:
        """Builds the container of a kind, with the rule of that kind applied.

        Pass a container to keep the entries somewhere else, a Redis store for
        example. The rule is applied either way: the fields are trimmed when an
        entry is written, the entries expire after the time to live and the
        least recently used ones are dropped past the limit.

        Parameters
        ----------
        kind: :class:`CacheKind`
            The kind of thing the container holds.
        container: :class:`MutableMapping` | :obj:`None`
            Where the entries are kept. Defaults to a plain dictionary.
        max_entries: :class:`int` | :obj:`None`
            How many entries to keep. The rule of the kind wins over this.
        """
        rule = self.rule_for(kind)
        if not rule.enabled:
            return NullCache()
        if rule.max_entries is not None:
            max_entries = rule.max_entries
        if container is not None:
            return RuledCache(container, rule)
        if max_entries is None and rule.ttl is None and rule.fields is None:
            return NativeDict()
        if max_entries is None:
            return RuledCache(NativeDict(), rule)
        return LRUCache(
            max_entries,
            ttl=rule.ttl,
            fields=rule.fields,
        )

    # Global/state caches

    def create_user_cache(self) -> MutableMapping[int, Any]:
        return self.cache_for(CacheKind.USER, max_entries=self.max_users)

    def create_guild_cache(self) -> MutableMapping[int, Any]:
        return self.cache_for(CacheKind.GUILD)

    def create_emoji_cache(self) -> MutableMapping[int, Any]:
        return self.cache_for(CacheKind.EMOJI)

    def create_sticker_cache(self) -> MutableMapping[int, Any]:
        return self.cache_for(CacheKind.STICKER)

    def create_poll_cache(self) -> MutableMapping[int, Any]:
        # A poll holds its whole message, so the cache must not grow forever.
        if self.max_polls is None:
            return NativeDict()
        return LRUCache(self.max_polls)

    def create_private_channel_cache(self) -> MutableMapping[int, Any]:
        return NativeDict()

    def create_private_channel_by_user_cache(self) -> MutableMapping[int, Any]:
        return NativeDict()

    def create_voice_client_cache(self) -> MutableMapping[int, Any]:
        return NativeDict()

    def create_sound_cache(self) -> MutableMapping[int, Any]:
        return NativeDict()

    # Guild-level caches

    def create_guild_channel_cache(self, guild: Any) -> MutableMapping[int, Any]:
        return self.cache_for(CacheKind.CHANNEL)

    def create_guild_member_cache(self, guild: Any) -> MutableMapping[int, Any]:
        rule = self.rule_for(CacheKind.MEMBER)
        if not rule.enabled:
            return NullCache()
        if self.max_total_members is not None:
            if self.max_total_members <= 0:
                return NullCache()
            if self._shared_member_store is None:
                max_per_guild = (
                    rule.max_entries
                    if rule.max_entries is not None
                    else self.max_members
                )
                self._shared_member_store = _SharedMemberStore(
                    max_total=self.max_total_members,
                    max_per_guild=max_per_guild,
                    ttl=rule.ttl,
                    fields=rule.fields,
                )
            return self._shared_member_store.view(getattr(guild, "id", 0))
        return self.cache_for(CacheKind.MEMBER, max_entries=self.max_members)

    def create_guild_thread_cache(self, guild: Any) -> MutableMapping[int, Any]:
        return NativeDict()

    def create_guild_voice_state_cache(self, guild: Any) -> MutableMapping[int, Any]:
        return NativeDict()

    def create_guild_scheduled_event_cache(
        self, guild: Any
    ) -> MutableMapping[int, Any]:
        return NativeDict()

    def create_guild_sound_cache(self, guild: Any) -> MutableMapping[int, Any]:
        return NativeDict()

    def create_guild_stage_instance_cache(self, guild: Any) -> MutableMapping[int, Any]:
        return NativeDict()

    def create_guild_role_cache(self, guild: Any) -> MutableMapping[int, Any]:
        return self.cache_for(CacheKind.ROLE)

    def create_message_cache(self) -> MessageCache | None:
        if self.max_messages is None:
            return None
        if _NativeMessageCache is not None:
            return _NativeMessageCache(self.max_messages)
        return deque(maxlen=self.max_messages)

    def clear_message_cache(self, current: MessageCache | None) -> MessageCache | None:
        """Return a cleared/reset message cache.

        Called when the state is cleared. The default implementation recreates
        the deque with the same ``maxlen``.
        """
        if self.max_messages is None or current is None:
            return None
        maxlen = getattr(current, "maxlen", self.max_messages)
        if _NativeMessageCache is not None:
            return _NativeMessageCache(maxlen)
        return deque(maxlen=maxlen)

    # UI stores

    def create_view_store(self, state: ConnectionState) -> ViewStore:
        from .ui.view import ViewStore

        return ViewStore(state)

    def create_modal_store(self, state: ConnectionState) -> ModalStore:
        from .ui.modal import ModalStore

        return ModalStore(state)


class CacheProvider(DefaultCacheProvider):
    """Alias for :class:`DefaultCacheProvider` for convenience."""


# Backwards-compatible alias used in some discussions/APIs.
CacheFactory = DefaultCacheProvider
