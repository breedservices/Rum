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

from collections.abc import Iterator
from typing import TYPE_CHECKING, TypeVar

from ..components import OverflowMenu as OverflowMenuComponent
from ..components import OverflowMenuGroup as OverflowMenuGroupComponent
from ..enums import ComponentType
from ..utils import find
from .item import ViewItem
from .menu_action_item import MenuActionItem

__all__ = ("OverflowMenu", "OverflowMenuGroup")

if TYPE_CHECKING:
    from typing_extensions import Self

    from ..types.components import (
        OverflowMenuComponent as OverflowMenuComponentPayload,
    )
    from .view import DesignerView

OM = TypeVar("OM", bound="OverflowMenu")
G = TypeVar("G", bound="OverflowMenuGroup")
V = TypeVar("V", bound="DesignerView", covariant=True)


class OverflowMenuGroup:
    """Represents a group of :class:`MenuActionItem` items in an :class:`OverflowMenu`.

    .. versionadded:: 2.8

    Parameters
    ----------
    *items: :class:`MenuActionItem`
        The initial items in this group.
    label: :class:`str` | :obj:`None`
        Header text displayed above the group; 1-80 characters.
    """

    __item_repr_attributes__: tuple[str, ...] = ("label", "items")

    def __init__(self, *items: MenuActionItem, label: str | None = None):
        if label is not None and (not label or len(label) > 80):
            raise ValueError("label must be between 1 and 80 characters")
        self.label: str | None = label
        self.items: list[MenuActionItem] = []
        self.parent: OverflowMenu | None = None
        for item in items:
            self.add_item(item)

    def __repr__(self) -> str:
        attrs = " ".join(
            f"{key}={getattr(self, key)!r}" for key in self.__item_repr_attributes__
        )
        return f"<{self.__class__.__name__} {attrs}>"

    @property
    def view(self) -> DesignerView | None:
        return self.parent.view if self.parent else None

    def add_item(self, item: MenuActionItem) -> Self:
        if not isinstance(item, MenuActionItem):
            raise TypeError(f"expected MenuActionItem not {item.__class__!r}")
        if len(self.items) >= 8:
            raise ValueError("maximum number of items exceeded")
        item.parent = self
        self.items.append(item)
        if self.parent is not None:
            self.parent._sync_underlying()
        return self

    def remove_item(self, item: MenuActionItem | str | int) -> Self:
        if isinstance(item, (str, int)):
            item = self.get_item(item)
        if item is None:
            return self
        try:
            if item.parent is self:
                self.items.remove(item)
                item.parent = None
                if self.parent is not None:
                    self.parent._sync_underlying()
        except ValueError:
            pass
        return self

    def get_item(self, id: str | int) -> MenuActionItem | None:
        if not id:
            return None
        attr = "id" if isinstance(id, int) else "custom_id"
        return find(lambda i: getattr(i, attr, None) == id, self.items)

    def walk_items(self) -> Iterator[MenuActionItem]:
        yield from self.items

    def _generate_underlying(self) -> OverflowMenuGroupComponent:
        return OverflowMenuGroupComponent(
            label=self.label,
            components=[item._generate_underlying() for item in self.items],
        )

    def to_component_dict(self):
        return self._generate_underlying().to_dict()

    @classmethod
    def from_component(
        cls: type[G], component: OverflowMenuGroupComponent
    ) -> G:
        from .view import _component_to_item

        items = [_component_to_item(c) for c in component.components]
        return cls(*items, label=component.label)


class OverflowMenu(ViewItem[V]):
    """Represents a UI Overflow Menu.

    .. versionadded:: 2.8

    Parameters
    ----------
    *groups: :class:`OverflowMenuGroup`
        The initial groups in this overflow menu.
    id: :class:`int` | :obj:`None`
        The overflow menu's ID.
    """

    __item_repr_attributes__: tuple[str, ...] = ("groups", "id")

    def __init__(self, *groups: OverflowMenuGroup, id: int | None = None):
        super().__init__()
        self.groups: list[OverflowMenuGroup] = []
        self._underlying = self._generate_underlying(id=id)
        for group in groups:
            self.add_group(group)

    def _generate_underlying(self, id: int | None = None) -> OverflowMenuComponent:
        super()._generate_underlying(OverflowMenuComponent)
        menu = OverflowMenuComponent._raw_construct(
            type=ComponentType.overflow_menu,
            id=id or self.id,
            groups=[],
        )
        for group in self.groups:
            menu.groups.append(group._generate_underlying())
        return menu

    def _sync_underlying(self) -> None:
        self._underlying = self._generate_underlying()

    def add_group(self, group: OverflowMenuGroup) -> Self:
        if not isinstance(group, OverflowMenuGroup):
            raise TypeError(f"expected OverflowMenuGroup not {group.__class__!r}")
        if len(self.groups) >= 8:
            raise ValueError("maximum number of groups exceeded")
        group.parent = self
        self.groups.append(group)
        self._sync_underlying()
        return self

    def remove_group(self, group: OverflowMenuGroup | int) -> Self:
        if isinstance(group, int):
            try:
                group = self.groups[group]
            except IndexError:
                return self
        if group is None:
            return self
        try:
            if group.parent is self:
                self.groups.remove(group)
                group.parent = None
                self._sync_underlying()
        except ValueError:
            pass
        return self

    def add_item(
        self, item: MenuActionItem, *, group: OverflowMenuGroup | None = None
    ) -> Self:
        if not isinstance(item, MenuActionItem):
            raise TypeError(f"expected MenuActionItem not {item.__class__!r}")
        if group is None:
            if not self.groups:
                group = OverflowMenuGroup()
                self.add_group(group)
            else:
                group = self.groups[0]
        elif group not in self.groups:
            raise ValueError("group is not part of this overflow menu")
        group.add_item(item)
        return self

    def remove_item(self, item: MenuActionItem | str | int) -> Self:
        if isinstance(item, (str, int)):
            item = self.get_item(item)
        if item is None:
            return self
        for group in self.groups:
            if item in group.items:
                group.remove_item(item)
                break
        return self

    def get_item(self, id: str | int) -> ViewItem | None:
        if not id:
            return None
        attr = "id" if isinstance(id, int) else "custom_id"
        for group in self.groups:
            for item in group.items:
                if getattr(item, attr, None) == id:
                    return item
        return None

    def walk_items(self) -> Iterator[ViewItem]:
        for group in self.groups:
            yield from group.walk_items()

    def is_dispatchable(self) -> bool:
        return any(item.is_dispatchable() for item in self.walk_items())

    def is_persistent(self) -> bool:
        return all(item.is_persistent() for item in self.walk_items())

    def disable_all_items(self, *, exclusions: list[ViewItem] | None = None) -> Self:
        for item in self.walk_items():
            if hasattr(item, "disabled") and (
                exclusions is None or item not in exclusions
            ):
                item.disabled = True
        return self

    def enable_all_items(self, *, exclusions: list[ViewItem] | None = None) -> Self:
        for item in self.walk_items():
            if hasattr(item, "disabled") and (
                exclusions is None or item not in exclusions
            ):
                item.disabled = False
        return self

    def refresh_component(self, component: OverflowMenuComponent) -> None:
        self.underlying = component
        for group, cgroup in zip(self.groups, component.groups):
            for item, citem in zip(group.items, cgroup.components):
                item.refresh_component(citem)

    def to_component_dict(self) -> OverflowMenuComponentPayload:
        self._sync_underlying()
        return super().to_component_dict()

    @classmethod
    def from_component(cls: type[OM], component: OverflowMenuComponent) -> OM:
        groups = [
            OverflowMenuGroup.from_component(group) for group in component.groups
        ]
        return cls(*groups, id=component.id)

    callback = None
