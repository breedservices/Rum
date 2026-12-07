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

Tests for type-4 (PRIMARY_ENTRY_POINT) Activity commands.
"""

import pytest

import rum
from rum.commands import PrimaryEntryPointCommand
from rum.errors import ClientException


async def test_type_is_four_and_dict_shape():
    called = []

    async def launch(ctx):
        called.append(ctx)

    cmd = PrimaryEntryPointCommand(
        launch,
        name="launch",
        description="Launch the Activity",
        handler=1,
    )
    cmd.integration_types = {rum.IntegrationType.guild_install}
    cmd.contexts = {rum.InteractionContextType.guild}

    assert cmd.type == 4
    assert cmd.qualified_name == "launch"

    data = cmd.to_dict()
    assert data["type"] == 4
    assert data["name"] == "launch"
    assert data["description"] == "Launch the Activity"
    assert data["handler"] == 1
    assert data["integration_types"] == [0]
    assert data["contexts"] == [0]

    ctx = object()
    await cmd._invoke(ctx)
    assert called == [ctx]


async def test_handler_optional_and_validated():
    async def launch(ctx): ...

    cmd = PrimaryEntryPointCommand(launch, name="launch", description="x")
    assert cmd.handler is None
    cmd.integration_types = {rum.IntegrationType.guild_install}
    cmd.contexts = {rum.InteractionContextType.guild}
    assert "handler" not in cmd.to_dict()

    with pytest.raises(ValueError):
        PrimaryEntryPointCommand(launch, name="launch", description="x", handler=3)


async def test_description_required_lengths():
    async def launch(ctx): ...

    with pytest.raises(ValueError):
        PrimaryEntryPointCommand(launch, name="launch", description="x" * 101)

    cmd = PrimaryEntryPointCommand(launch, name="launch")
    assert cmd.description  # derived default


async def test_only_ctx_parameter_allowed():
    async def too_many(ctx, extra): ...

    with pytest.raises(ClientException):
        PrimaryEntryPointCommand(too_many, name="launch", description="x")

    async def no_params(): ...

    with pytest.raises(ClientException):
        PrimaryEntryPointCommand(no_params, name="launch", description="x")


def test_bot_registration_and_copy():
    bot = rum.Bot()

    @bot.primary_entry_point_command(name="launch", handler=1, description="Launch")
    async def launch(ctx): ...

    pending = [
        cmd for cmd in bot.pending_application_commands if isinstance(cmd, PrimaryEntryPointCommand)
    ]
    assert len(pending) == 1
    cmd = pending[0]
    assert cmd.type == 4
    assert cmd.handler == 1

    copied = cmd.copy()
    assert isinstance(copied, PrimaryEntryPointCommand)
    assert copied.handler == 1
