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

import pytest

from rum import ui
from rum.components import (
    ActionRow,
    Collapsible,
    ColorPicker,
    Container,
    MenuActionItem,
    OverflowMenu,
    Section,
    TextDisplay,
    Thumbnail,
    _component_factory,
)
from rum.enums import ComponentType, MenuActionItemStyle, ThumbnailSize


def _strip_none_ids(value):
    if isinstance(value, dict):
        return {
            key: _strip_none_ids(item)
            for key, item in value.items()
            if not (key == "id" and item is None)
        }
    if isinstance(value, list):
        return [_strip_none_ids(item) for item in value]
    return value


def test_new_component_types_and_enums():
    assert ComponentType.collapsible.value == 24
    assert ComponentType.overflow_menu.value == 25
    assert ComponentType.menu_action_item.value == 26
    assert ComponentType.color_picker.value == 28
    assert int(MenuActionItemStyle.default) == 1
    assert int(MenuActionItemStyle.danger) == 2
    assert int(MenuActionItemStyle.link) == 3
    assert int(ThumbnailSize.large_responsive) == 0
    assert int(ThumbnailSize.large) == 1
    assert int(ThumbnailSize.medium_responsive) == 2
    assert int(ThumbnailSize.medium) == 3
    assert int(ThumbnailSize.small) == 4


def test_collapsible_parse_and_serialize():
    payload = {
        "type": 24,
        "id": 7,
        "items": [
            {
                "label": "New Content",
                "description": "What changed",
                "expanded": True,
                "components": [
                    {"type": 10, "content": "New stuff"},
                    {
                        "type": 1,
                        "components": [
                            {
                                "type": 2,
                                "id": 9,
                                "style": 5,
                                "url": "https://example.com",
                                "label": "Open",
                                "disabled": False,
                            }
                        ],
                    },
                ],
            },
            {
                "label": "Fixes",
                "components": [{"type": 10, "content": "Fixed stuff"}],
            },
        ],
    }
    component = _component_factory(payload)
    assert isinstance(component, Collapsible)
    assert component.type is ComponentType.collapsible
    assert component.id == 7
    assert len(component.items) == 2
    assert component.items[0].label == "New Content"
    assert component.items[0].description == "What changed"
    assert component.items[0].expanded is True
    assert component.items[1].expanded is False
    assert isinstance(component.items[0].components[0], TextDisplay)
    assert isinstance(component.items[0].components[1], ActionRow)
    assert _strip_none_ids(component.to_dict()) == payload
    assert [type(c).__name__ for c in component.walk_components()] == [
        "TextDisplay",
        "Button",
        "TextDisplay",
    ]
    assert component.get_component(9).label == "Open"


def test_overflow_menu_parse_and_serialize():
    payload = {
        "type": 1,
        "components": [
            {
                "type": 2,
                "custom_id": "mute",
                "label": "Mute",
                "style": 1,
                "disabled": False,
            },
            {
                "type": 25,
                "groups": [
                    {
                        "label": "Additional Actions",
                        "components": [
                            {
                                "type": 26,
                                "custom_id": "kick",
                                "label": "Kick",
                                "style": 1,
                            },
                            {
                                "type": 26,
                                "custom_id": "ban",
                                "label": "Ban",
                                "style": 2,
                                "description": "Remove the member",
                            },
                        ],
                    },
                    {
                        "components": [
                            {
                                "type": 26,
                                "label": "View History",
                                "style": 3,
                                "url": "https://discord.com/developers/docs",
                            }
                        ]
                    },
                ],
            },
        ],
    }
    row = _component_factory(payload)
    assert isinstance(row, ActionRow)
    assert row.width == 2
    menu = row.children[1]
    assert isinstance(menu, OverflowMenu)
    assert menu.type is ComponentType.overflow_menu
    assert len(menu.groups) == 2
    assert menu.groups[0].label == "Additional Actions"
    assert isinstance(menu.groups[0].components[0], MenuActionItem)
    assert menu.groups[0].components[0].style is MenuActionItemStyle.default
    assert menu.groups[0].components[1].style is MenuActionItemStyle.danger
    assert menu.groups[1].components[0].style is MenuActionItemStyle.link
    assert menu.groups[1].components[0].url == "https://discord.com/developers/docs"
    assert _strip_none_ids(row.to_dict()) == payload
    assert row.get_component("kick").label == "Kick"
    assert menu.get_component("ban").description == "Remove the member"
    assert [type(c).__name__ for c in menu.walk_components()] == [
        "MenuActionItem",
        "MenuActionItem",
        "MenuActionItem",
    ]


def test_section_overflow_menu_accessory():
    payload = {
        "type": 9,
        "components": [{"type": 10, "content": "Choose an action"}],
        "accessory": {
            "type": 25,
            "groups": [
                {
                    "components": [
                        {
                            "type": 26,
                            "custom_id": "kick",
                            "label": "Kick",
                            "style": 1,
                        }
                    ]
                }
            ],
        },
    }
    section = _component_factory(payload)
    assert isinstance(section, Section)
    assert isinstance(section.accessory, OverflowMenu)
    assert section.get_component("kick").label == "Kick"
    assert _strip_none_ids(section.to_dict()) == payload


def test_color_picker_parse_and_serialize():
    payload = {
        "type": 18,
        "id": 1,
        "label": "Accent color",
        "description": "Used on your team's cards.",
        "component": {
            "type": 28,
            "id": 2,
            "custom_id": "accent_color",
            "default": 5793266,
        },
    }
    label = _component_factory(payload)
    picker = label.component
    assert isinstance(picker, ColorPicker)
    assert picker.type is ComponentType.color_picker
    assert picker.id == 2
    assert picker.custom_id == "accent_color"
    assert picker.required is True
    assert picker.default == 5793266
    assert _strip_none_ids(label.to_dict()) == payload

    optional = _component_factory(
        {"type": 28, "custom_id": "banner_color", "required": False}
    )
    assert optional.to_dict() == {
        "type": 28,
        "custom_id": "banner_color",
        "required": False,
    }


def test_thumbnail_size():
    payload = {
        "type": 11,
        "media": {"url": "https://example.com/image.png"},
        "size": 3,
    }
    thumbnail = _component_factory(payload)
    assert isinstance(thumbnail, Thumbnail)
    assert thumbnail.size is ThumbnailSize.medium
    assert _strip_none_ids(thumbnail.to_dict()) == payload

    default = _component_factory(
        {"type": 11, "media": {"url": "https://example.com/image.png"}}
    )
    assert default.size is ThumbnailSize.large_responsive
    assert default.to_dict()["size"] == 0


def test_component_embed_example_roundtrip():
    payload = {
        "type": 17,
        "accent_color": 5793266,
        "components": [
            {"type": 10, "content": "# Patch Notes"},
            {
                "type": 24,
                "items": [
                    {
                        "label": "New Content",
                        "expanded": True,
                        "components": [
                            {"type": 10, "content": "New stuff"},
                            {
                                "type": 1,
                                "components": [
                                    {
                                        "type": 2,
                                        "style": 5,
                                        "url": "https://example.com",
                                        "label": "Open",
                                    },
                                    {
                                        "type": 25,
                                        "groups": [
                                            {
                                                "label": "Actions",
                                                "components": [
                                                    {
                                                        "type": 26,
                                                        "id": 5,
                                                        "label": "View",
                                                        "style": 3,
                                                        "url": "https://example.com",
                                                    }
                                                ],
                                            }
                                        ],
                                    },
                                ],
                            },
                        ],
                    }
                ],
            },
            {
                "type": 9,
                "components": [{"type": 10, "content": "Hi"}],
                "accessory": {
                    "type": 11,
                    "media": {"url": "https://example.com/a.png"},
                    "size": 3,
                },
            },
        ],
    }
    container = _component_factory(payload)
    assert isinstance(container, Container)
    assert container.to_dict()["components"][1]["type"] == 24
    assert container.to_dict()["components"][2]["accessory"]["size"] == 3
    assert container.get_component(5).label == "View"


async def test_ui_collapsible_and_overflow_menu_serialization():
    kick = ui.MenuActionItem(label="Kick", custom_id="kick")
    ban = ui.MenuActionItem(
        label="Ban", custom_id="ban", style=MenuActionItemStyle.danger
    )
    link = ui.MenuActionItem(
        label="View History",
        style=MenuActionItemStyle.link,
        url="https://discord.com/developers/docs",
    )
    menu = ui.OverflowMenu(
        ui.OverflowMenuGroup(kick, ban, label="Additional Actions"),
        ui.OverflowMenuGroup(link),
    )
    row = ui.ActionRow(ui.Button(label="Mute", custom_id="mute"), menu)
    assert row.width == 2
    assert row.get_item("kick") is kick
    assert row.get_item("ban") is ban
    assert menu.get_item("kick") is kick
    assert menu.is_dispatchable() is True
    assert menu.is_persistent() is True

    collapsible = ui.Collapsible(
        ui.CollapsibleItem(
            ui.TextDisplay("New stuff"), label="New Content", expanded=True
        ),
        ui.CollapsibleItem(ui.TextDisplay("Fixed stuff"), label="Fixes"),
    )
    assert collapsible.get_item("x") is None
    assert [type(item).__name__ for item in collapsible.walk_items()] == [
        "TextDisplay",
        "TextDisplay",
    ]

    container = ui.Container(
        ui.TextDisplay("# Patch Notes"),
        collapsible,
        row,
        colour=0x5865F2,
    )
    assert container.get_item("kick") is kick
    assert container.get_item("ban") is ban

    view = ui.DesignerView(container)
    payload = view.to_components()
    assert payload[0]["components"][1]["type"] == 24
    assert payload[0]["components"][2]["components"][1]["type"] == 25

    roundtrip = ui.DesignerView.from_dict(payload)
    assert roundtrip.to_components() == payload
    assert roundtrip.get_item("kick").label == "Kick"
    assert roundtrip.get_item("ban").label == "Ban"


async def test_ui_action_row_overflow_menu_and_section_accessory():
    menu = ui.OverflowMenu(
        ui.OverflowMenuGroup(
            ui.MenuActionItem(label="Kick", custom_id="kick"),
            label="Actions",
        )
    )
    row = ui.ActionRow()
    row.add_overflow_menu(
        ui.OverflowMenuGroup(
            ui.MenuActionItem(label="Kick", custom_id="kick"),
            label="Actions",
        )
    )
    assert row.width == 1
    assert row.get_item("kick").label == "Kick"

    section = ui.Section(ui.TextDisplay("Hello"))
    section.set_accessory(menu)
    assert section.get_item("kick").label == "Kick"
    assert section.is_dispatchable() is True
    assert section.to_component_dict()["accessory"]["type"] == 25

    section.set_thumbnail(
        "https://example.com/image.png", size=ThumbnailSize.small
    )
    assert section.to_component_dict()["accessory"]["size"] == 4


def test_ui_menu_action_item_validation():
    item = ui.MenuActionItem(label="Kick", custom_id="kick")
    assert item.custom_id == "kick"
    assert item.style is MenuActionItemStyle.default
    assert item.to_component_dict()["type"] == 26

    generated = ui.MenuActionItem(label="Generated")
    assert generated.custom_id is not None
    assert len(generated.custom_id) == 32

    link = ui.MenuActionItem(
        label="Open", style=MenuActionItemStyle.link, url="https://example.com"
    )
    assert link.custom_id is None
    assert link.url == "https://example.com"
    assert link.is_dispatchable() is False
    assert link.is_persistent() is True

    with pytest.raises(ValueError):
        ui.MenuActionItem(label="Open", style=MenuActionItemStyle.link)
    with pytest.raises(TypeError):
        ui.MenuActionItem(
            label="Open",
            style=MenuActionItemStyle.link,
            url="https://example.com",
            custom_id="open",
        )
    with pytest.raises(TypeError):
        ui.MenuActionItem(
            label="Open", custom_id="open", url="https://example.com"
        )
    with pytest.raises(ValueError):
        ui.MenuActionItem(label="")
    with pytest.raises(ValueError):
        ui.MenuActionItem(label="x" * 81)
    with pytest.raises(ValueError):
        ui.MenuActionItem(label="x", description="y" * 101)


def test_ui_overflow_menu_and_collapsible_limits():
    menu = ui.OverflowMenu()
    group = ui.OverflowMenuGroup(label="Actions")
    menu.add_group(group)
    for index in range(8):
        group.add_item(ui.MenuActionItem(label=f"Item {index}", custom_id=f"i{index}"))
    with pytest.raises(ValueError):
        group.add_item(ui.MenuActionItem(label="Too many", custom_id="too-many"))

    menu2 = ui.OverflowMenu()
    for index in range(8):
        menu2.add_group(ui.OverflowMenuGroup(label=f"Group {index}"))
    with pytest.raises(ValueError):
        menu2.add_group(ui.OverflowMenuGroup(label="Too many"))

    collapsible = ui.Collapsible()
    for index in range(10):
        collapsible.add_item(
            ui.CollapsibleItem(ui.TextDisplay(str(index)), label=f"Item {index}")
        )
    with pytest.raises(ValueError):
        collapsible.add_item(ui.CollapsibleItem(ui.TextDisplay("x"), label="Too many"))


async def test_ui_color_picker_and_label():
    picker = ui.ColorPicker(custom_id="accent", default=0x5865F2)
    assert picker.custom_id == "accent"
    assert picker.default == 0x5865F2
    assert picker.required is True
    assert picker.value is None
    assert picker.to_component_dict() == {
        "type": 28,
        "custom_id": "accent",
        "default": 0x5865F2,
    }

    label = ui.Label("Accent color", description="Used on your team's cards.")
    label.set_color_picker(custom_id="accent", default=0x5865F2)
    assert isinstance(label.item, ui.ColorPicker)
    assert label.to_component_dict()["component"]["type"] == 28

    modal = ui.DesignerModal(label, title="Team Setup")
    payload = modal.to_dict()
    assert payload["components"][0]["component"]["type"] == 28
    assert payload["components"][0]["component"]["default"] == 0x5865F2

    label.refresh_from_modal(
        None, {"component": {"type": 28, "custom_id": "accent", "value": 0x57F287}}
    )
    assert label.item.value == 0x57F287

    with pytest.raises(TypeError):
        ui.DesignerModal(ui.ColorPicker(custom_id="accent"), title="Bad")
    with pytest.raises(ValueError):
        ui.ColorPicker(default=-1)
    with pytest.raises(ValueError):
        ui.ColorPicker(default=0x1000000)
    with pytest.raises(TypeError):
        ui.ColorPicker(default=True)


async def test_ui_thumbnail_size():
    thumbnail = ui.Thumbnail(
        "https://example.com/image.png", size=ThumbnailSize.medium
    )
    assert thumbnail.size is ThumbnailSize.medium
    assert thumbnail.to_component_dict()["size"] == 3

    thumbnail.size = ThumbnailSize.small
    assert thumbnail.to_component_dict()["size"] == 4
