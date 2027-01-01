"""Tests for permission overwrites and permission resolution."""

from types import SimpleNamespace

import pytest

from rum.abc import GuildChannel, _Overwrites
from rum.member import Member
from rum.permissions import PermissionOverwrite, Permissions
from rum.role import Role
from rum.utils import SnowflakeList

VIEW_CHANNEL = 1 << 10
SEND_MESSAGES = 1 << 11
SEND_TTS_MESSAGES = 1 << 12
MANAGE_MESSAGES = 1 << 13
EMBED_LINKS = 1 << 14
ATTACH_FILES = 1 << 15
READ_MESSAGE_HISTORY = 1 << 16
ADD_REACTIONS = 1 << 6
ADMINISTRATOR = 1 << 3
MANAGE_ROLES = 1 << 28


def make_role(guild, role_id, permissions):
    return Role(
        guild=guild,
        state=None,
        data={
            "id": str(role_id),
            "name": str(role_id),
            "permissions": str(permissions),
            "colors": {
                "primary_color": 0,
                "secondary_color": None,
                "tertiary_color": None,
            },
        },
    )


def make_guild():
    guild = SimpleNamespace(id=100, owner_id=999, _roles={})
    default = make_role(guild, 100, VIEW_CHANNEL | SEND_MESSAGES | READ_MESSAGE_HISTORY)
    role = make_role(guild, 200, MANAGE_MESSAGES | ADD_REACTIONS)
    admin = make_role(guild, 300, ADMINISTRATOR)
    guild.default_role = default
    guild._roles = {default.id: default, role.id: role, admin.id: admin}
    guild.get_role = guild._roles.get
    return guild


def make_channel(guild, overwrites=()):
    channel = SimpleNamespace(guild=guild, _overwrites=list(overwrites))
    return channel


class FakeMember:
    def __init__(self, guild, member_id, role_ids=()):
        self.id = member_id
        self.guild = guild
        self._roles = SnowflakeList(role_ids)

    @property
    def roles(self):
        roles = [
            self.guild._roles[role_id]
            for role_id in self._roles
            if role_id in self.guild._roles
        ]
        if self.guild.default_role is not None:
            roles.append(self.guild.default_role)
        return roles


def make_member(guild, member_id, role_ids=()):
    return FakeMember(guild, member_id, role_ids)


def test_permission_overwrite_bits_and_aliases():
    overwrite = PermissionOverwrite(
        manage_messages=True, send_messages=False, read_messages=True
    )
    assert overwrite.manage_messages is True
    assert overwrite.send_messages is False
    assert overwrite.read_messages is True
    assert overwrite.view_channel is True
    assert overwrite.add_reactions is None
    assert overwrite.is_empty() is False

    overwrite.manage_permissions = True
    assert overwrite.manage_roles is True
    overwrite.manage_permissions = None
    assert overwrite.manage_roles is None

    overwrite.manage_messages = None
    overwrite.send_messages = None
    overwrite.read_messages = None
    assert overwrite.is_empty() is True


def test_permission_overwrite_pair_and_from_pair():
    allow = Permissions(manage_messages=True, view_channel=True)
    deny = Permissions(send_messages=True, manage_messages=True)
    overwrite = PermissionOverwrite.from_pair(allow, deny)
    assert overwrite.manage_messages is False
    assert overwrite.send_messages is False
    assert overwrite.view_channel is True

    allow_out, deny_out = overwrite.pair()
    assert allow_out.value == VIEW_CHANNEL
    assert deny_out.value == SEND_MESSAGES | MANAGE_MESSAGES
    assert PermissionOverwrite.from_pair(allow_out, deny_out) == overwrite


def test_permission_overwrite_update_and_errors():
    overwrite = PermissionOverwrite()
    overwrite.update(manage_messages=True, unknown=True)
    assert overwrite.manage_messages is True
    assert "unknown" not in dict(overwrite)

    with pytest.raises(ValueError):
        PermissionOverwrite(unknown=True)

    with pytest.raises(TypeError):
        overwrite.manage_messages = "yes"

    items = dict(overwrite)
    assert "view_channel" in items
    assert "read_messages" not in items


def test_permissions_for_member_overwrites_and_implications():
    guild = make_guild()
    overwrites = [
        _Overwrites(
            {
                "id": str(guild.id),
                "allow": "0",
                "deny": str(SEND_MESSAGES),
                "type": 0,
            }
        ),
        _Overwrites(
            {
                "id": "200",
                "allow": str(ATTACH_FILES),
                "deny": "0",
                "type": 0,
            }
        ),
        _Overwrites(
            {
                "id": "500",
                "allow": str(MANAGE_ROLES),
                "deny": "0",
                "type": 1,
            }
        ),
    ]
    channel = make_channel(guild, overwrites)
    member = make_member(guild, 500, (200,))
    resolved = GuildChannel.permissions_for(channel, member)
    assert resolved.view_channel is True
    assert resolved.read_message_history is True
    assert resolved.manage_messages is True
    assert resolved.add_reactions is True
    assert resolved.manage_roles is True
    assert resolved.send_messages is False
    assert resolved.attach_files is False
    assert resolved.send_tts_messages is False
    assert resolved.embed_links is False


def test_permissions_for_admin_and_owner():
    guild = make_guild()
    channel = make_channel(guild)
    admin_member = make_member(guild, 501, (300,))
    owner_member = make_member(guild, 999, ())
    assert GuildChannel.permissions_for(channel, admin_member) == Permissions.all()
    assert GuildChannel.permissions_for(channel, owner_member) == Permissions.all()


def test_permissions_for_role():
    guild = make_guild()
    overwrites = [
        _Overwrites(
            {
                "id": str(guild.id),
                "allow": "0",
                "deny": str(SEND_MESSAGES),
                "type": 0,
            }
        ),
        _Overwrites(
            {
                "id": "200",
                "allow": str(MANAGE_ROLES),
                "deny": "0",
                "type": 0,
            }
        ),
    ]
    channel = make_channel(guild, overwrites)
    resolved = GuildChannel.permissions_for(channel, guild._roles[200])
    assert resolved.view_channel is True
    assert resolved.manage_messages is True
    assert resolved.manage_roles is True
    assert resolved.send_messages is False


def test_member_guild_permissions():
    guild = make_guild()
    member = FakeMember(guild, 500, (200,))
    resolved = Member.guild_permissions.fget(member)
    assert resolved.view_channel is True
    assert resolved.send_messages is True
    assert resolved.manage_messages is True
    assert resolved.add_reactions is True

    admin_member = FakeMember(guild, 501, (300,))
    assert Member.guild_permissions.fget(admin_member) == Permissions.all()
