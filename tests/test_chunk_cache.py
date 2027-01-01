from types import SimpleNamespace

from rum.flags import MemberCacheFlags
from rum.state import ConnectionState


class _FakeGuild:
    def __init__(self) -> None:
        self.id = 123
        self._members = {}

    def get_member(self, user_id):
        return self._members.get(user_id)

    def _add_member(self, member) -> None:
        self._members[member.id] = member


def test_orphan_chunk_members_are_cached() -> None:
    state = object.__new__(ConnectionState)
    guild = _FakeGuild()
    state._chunk_requests = {}
    state._get_guild = lambda guild_id: guild if guild_id == guild.id else None
    state.member_cache_flags = MemberCacheFlags.all()

    members = [
        SimpleNamespace(id=1, joined_at=None),
        SimpleNamespace(id=2, joined_at=None),
    ]

    state.process_chunk_requests(guild.id, "missing-nonce", members, True)

    assert set(guild._members) == {1, 2}
