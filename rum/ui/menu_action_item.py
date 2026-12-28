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

import os
from typing import TYPE_CHECKING, TypeVar

from ..components import MenuActionItem as MenuActionItemComponent
from ..enums import ComponentType, MenuActionItemStyle
from ..partial_emoji import PartialEmoji, _EmojiTag
from .item import ViewItem

__all__ = ("MenuActionItem",)

if TYPE_CHECKING:
    from ..emoji import AppEmoji, GuildEmoji
    from ..types.components import (
        MenuActionItemComponent as MenuActionItemComponentPayload,
    )
    from .view import BaseView

M = TypeVar("M", bound="MenuActionItem")
V = TypeVar("V", bound="BaseView", covariant=True)


class MenuActionItem(ViewItem[V]):
    """Represents a UI menu action item used in an :class:`OverflowMenu`.

    .. versionadded:: 2.8

    Parameters
    ----------
    label: :class:`str`
        Text that appears on the item; 1-80 characters.
    style: :class:`MenuActionItemStyle`
        The style of the item. Defaults to :attr:`MenuActionItemStyle.default`.
    custom_id: :class:`str` | :obj:`None`
        The custom ID of the item that gets received during an interaction.
        Non-link items must have a custom ID; link items must not.
    description: :class:`str` | :obj:`None`
        Text that appears below the label; 1-100 characters.
    url: :class:`str` | :obj:`None`
        URL for link-style items; max 512 characters.
    emoji: :class:`PartialEmoji` | :class:`GuildEmoji` | :class:`AppEmoji` | :class:`str` | :obj:`None`
        The emoji of the item, if available.
    disabled: :class:`bool`
        Whether the item is disabled. Defaults to ``False``.
    id: :class:`int` | :obj:`None`
        The item's ID.
    """

    __item_repr_attributes__: tuple[str, ...] = (
        "style",
        "url",
        "disabled",
        "label",
        "description",
        "emoji",
        "custom_id",
        "id",
    )

    def __init__(
        self,
        *,
        label: str,
        style: MenuActionItemStyle = MenuActionItemStyle.default,
        custom_id: str | None = None,
        description: str | None = None,
        url: str | None = None,
        emoji: str | GuildEmoji | AppEmoji | PartialEmoji | None = None,
        disabled: bool = False,
        id: int | None = None,
    ):
        super().__init__()
        if not label or len(str(label)) > 80:
            raise ValueError("label must be between 1 and 80 characters")
        if description is not None and (
            not description or len(str(description)) > 100
        ):
            raise ValueError("description must be between 1 and 100 characters")
        if custom_id is not None and (not custom_id or len(str(custom_id)) > 100):
            raise ValueError("custom_id must be between 1 and 100 characters")
        if url is not None and (not url or len(str(url)) > 512):
            raise ValueError("url must be between 1 and 512 characters")
        if custom_id is not None and url is not None:
            raise TypeError("cannot mix both url and custom_id with MenuActionItem")
        if not isinstance(custom_id, str) and custom_id is not None:
            raise TypeError(
                f"expected custom_id to be str, not {custom_id.__class__.__name__}"
            )

        if url is not None:
            style = MenuActionItemStyle.link
        if style is MenuActionItemStyle.link:
            if url is None:
                raise ValueError("link style MenuActionItem requires a url")
            if custom_id is not None:
                raise TypeError("link style MenuActionItem cannot have a custom_id")
        else:
            if custom_id is None:
                custom_id = os.urandom(16).hex()

        self._provided_custom_id = custom_id is not None
        if emoji is not None:
            if isinstance(emoji, str):
                emoji = PartialEmoji.from_str(emoji)
            elif isinstance(emoji, _EmojiTag):
                emoji = emoji._to_partial()
            else:
                raise TypeError(
                    "expected emoji to be str, GuildEmoji, AppEmoji, or PartialEmoji not"
                    f" {emoji.__class__}"
                )

        self._underlying = self._generate_underlying(
            custom_id=custom_id,
            label=label,
            style=style,
            description=description,
            url=url,
            emoji=emoji,
            disabled=disabled,
            id=id,
        )

    def _generate_underlying(
        self,
        style: MenuActionItemStyle | None = None,
        label: str | None = None,
        disabled: bool | None = None,
        custom_id: str | None = None,
        description: str | None = None,
        url: str | None = None,
        emoji: str | GuildEmoji | AppEmoji | PartialEmoji | None = None,
        id: int | None = None,
    ) -> MenuActionItemComponent:
        super()._generate_underlying(MenuActionItemComponent)
        return MenuActionItemComponent._raw_construct(
            type=ComponentType.menu_action_item,
            custom_id=custom_id or self.custom_id,
            label=label or self.label,
            style=style or self.style,
            description=description if description is not None else self.description,
            url=url or self.url,
            emoji=emoji or self.emoji,
            disabled=disabled if disabled is not None else self.disabled,
            id=id or self.id,
        )

    @property
    def style(self) -> MenuActionItemStyle:
        """The style of the item."""
        return self.underlying.style

    @style.setter
    def style(self, value: MenuActionItemStyle):
        self.underlying.style = value

    @property
    def custom_id(self) -> str | None:
        """The ID of the item that gets received during an interaction.

        If this item is for a URL, it does not have a custom ID.
        """
        return self.underlying.custom_id

    @custom_id.setter
    def custom_id(self, value: str | None):
        if value is not None and not isinstance(value, str):
            raise TypeError("custom_id must be None or str")
        if value is not None and (not value or len(value) > 100):
            raise ValueError("custom_id must be between 1 and 100 characters")
        self.underlying.custom_id = value
        self._provided_custom_id = value is not None

    @property
    def label(self) -> str:
        """The label of the item."""
        return self.underlying.label

    @label.setter
    def label(self, value: str):
        if not value or len(str(value)) > 80:
            raise ValueError("label must be between 1 and 80 characters")
        self.underlying.label = str(value)

    @property
    def description(self) -> str | None:
        """The description of the item, if available."""
        return self.underlying.description

    @description.setter
    def description(self, value: str | None):
        if value is not None and (not value or len(str(value)) > 100):
            raise ValueError("description must be between 1 and 100 characters")
        self.underlying.description = value

    @property
    def url(self) -> str | None:
        """The URL this item sends you to."""
        return self.underlying.url

    @url.setter
    def url(self, value: str | None):
        if value is not None and not isinstance(value, str):
            raise TypeError("url must be None or str")
        if value is not None and (not value or len(value) > 512):
            raise ValueError("url must be between 1 and 512 characters")
        self.underlying.url = value

    @property
    def emoji(self) -> PartialEmoji | None:
        """The emoji of the item, if available."""
        return self.underlying.emoji

    @emoji.setter
    def emoji(self, value: str | GuildEmoji | AppEmoji | PartialEmoji | None):
        if value is None:
            self.underlying.emoji = None
        elif isinstance(value, str):
            self.underlying.emoji = PartialEmoji.from_str(value)
        elif isinstance(value, _EmojiTag):
            self.underlying.emoji = value._to_partial()
        else:
            raise TypeError(
                "expected str, GuildEmoji, AppEmoji, or PartialEmoji, received"
                f" {value.__class__} instead"
            )

    @property
    def disabled(self) -> bool:
        """Whether the item is disabled or not."""
        return self.underlying.disabled

    @disabled.setter
    def disabled(self, value: bool):
        self.underlying.disabled = bool(value)

    @property
    def width(self) -> int:
        """The width of the item in the UI layout."""
        return 1

    @classmethod
    def from_component(
        cls: type[M], component: MenuActionItemComponent
    ) -> M:
        return cls(
            style=component.style,
            label=component.label,
            disabled=component.disabled,
            custom_id=component.custom_id,
            description=component.description,
            url=component.url,
            emoji=component.emoji,
            id=component.id,
        )

    def to_component_dict(self) -> MenuActionItemComponentPayload:
        return super().to_component_dict()

    def is_dispatchable(self) -> bool:
        return (self.custom_id is not None) and (
            bool(self.view._store) if self.view else True
        )

    def is_storable(self) -> bool:
        return self.is_dispatchable()

    def is_persistent(self) -> bool:
        if self.style is MenuActionItemStyle.link:
            return self.url is not None
        return super().is_persistent()

    def refresh_component(self, component: MenuActionItemComponent) -> None:
        self.underlying = component
