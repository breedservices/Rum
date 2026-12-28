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

from ..components import Collapsible as CollapsibleComponent
from ..components import CollapsibleItem as CollapsibleItemComponent
from ..enums import ComponentType
from ..utils import find
from .item import ViewItem

__all__ = ("Collapsible", "CollapsibleItem")

if TYPE_CHECKING:
    from typing_extensions import Self

    from ..types.components import (
        CollapsibleComponent as CollapsibleComponentPayload,
    )
    from .view import DesignerView

C = TypeVar("C", bound="Collapsible")
CI = TypeVar("CI", bound="CollapsibleItem")
V = TypeVar("V", bound="DesignerView", covariant=True)


class CollapsibleItem:
    """Represents an item inside a :class:`Collapsible`.

    .. versionadded:: 2.8

    Parameters
    ----------
    *items: :class:`ViewItem`
        The initial items in this collapsible item.
    label: :class:`str`
        Text displayed for the item; 1-100 characters.
    description: :class:`str` | :obj:`None`
        Text displayed below the label; 1-100 characters.
    expanded: :class:`bool`
        Whether the item is expanded when the message is first displayed.
    """

    __item_repr_attributes__: tuple[str, ...] = (
        "label",
        "description",
        "expanded",
        "items",
    )

    def __init__(
        self,
        *items: ViewItem,
        label: str,
        description: str | None = None,
        expanded: bool = False,
    ):
        if not label or len(label) > 100:
            raise ValueError("label must be between 1 and 100 characters")
        if description is not None and (not description or len(description) > 100):
            raise ValueError("description must be between 1 and 100 characters")
        self.label: str = label
        self.description: str | None = description
        self.expanded: bool = expanded
        self.items: list[ViewItem] = []
        self.parent: Collapsible | None = None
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

    def add_item(self, item: ViewItem) -> Self:
        if not isinstance(item, ViewItem):
            raise TypeError(f"expected ViewItem not {item.__class__!r}")
        item.parent = self
        self.items.append(item)
        if self.parent is not None:
            self.parent._sync_underlying()
        return self

    def remove_item(self, item: ViewItem | str | int) -> Self:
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
            elif item.parent is not None:
                item.parent.remove_item(item)
        except ValueError:
            pass
        return self

    def get_item(self, id: str | int) -> ViewItem | None:
        if not id:
            return None
        attr = "id" if isinstance(id, int) else "custom_id"
        child = find(lambda i: getattr(i, attr, None) == id, self.items)
        if not child:
            for i in self.items:
                if hasattr(i, "get_item"):
                    if child := i.get_item(id):
                        return child
        return child

    def walk_items(self) -> Iterator[ViewItem]:
        for item in self.items:
            if hasattr(item, "walk_items"):
                yield from item.walk_items()
            else:
                yield item

    def _generate_underlying(self) -> CollapsibleItemComponent:
        return CollapsibleItemComponent(
            label=self.label,
            description=self.description,
            expanded=self.expanded,
            components=[item._generate_underlying() for item in self.items],
        )

    def to_component_dict(self):
        return self._generate_underlying().to_dict()

    @classmethod
    def from_component(
        cls: type[CI], component: CollapsibleItemComponent
    ) -> CI:
        from .view import _component_to_item

        items = [_component_to_item(c) for c in component.components]
        return cls(
            *items,
            label=component.label,
            description=component.description,
            expanded=component.expanded,
        )


class Collapsible(ViewItem[V]):
    """Represents a UI Collapsible.

    .. versionadded:: 2.8

    Parameters
    ----------
    *items: :class:`CollapsibleItem`
        The initial items in this collapsible.
    id: :class:`int` | :obj:`None`
        The collapsible's ID.
    """

    __item_repr_attributes__: tuple[str, ...] = ("items", "id")

    def __init__(self, *items: CollapsibleItem, id: int | None = None):
        super().__init__()
        self.items: list[CollapsibleItem] = []
        self._underlying = self._generate_underlying(id=id)
        for item in items:
            self.add_item(item)

    def _generate_underlying(self, id: int | None = None) -> CollapsibleComponent:
        super()._generate_underlying(CollapsibleComponent)
        collapsible = CollapsibleComponent._raw_construct(
            type=ComponentType.collapsible,
            id=id or self.id,
            items=[],
        )
        for item in self.items:
            collapsible.items.append(item._generate_underlying())
        return collapsible

    def _sync_underlying(self) -> None:
        self._underlying = self._generate_underlying()

    def add_item(self, item: CollapsibleItem) -> Self:
        if not isinstance(item, CollapsibleItem):
            raise TypeError(f"expected CollapsibleItem not {item.__class__!r}")
        if len(self.items) >= 10:
            raise ValueError("maximum number of items exceeded")
        item.parent = self
        self.items.append(item)
        self._sync_underlying()
        return self

    def remove_item(self, item: CollapsibleItem | str | int) -> Self:
        if isinstance(item, (str, int)):
            item = self.get_item(item)
        if item is None:
            return self
        try:
            if item.parent is self:
                self.items.remove(item)
                item.parent = None
                self._sync_underlying()
            elif item.parent is not None:
                item.parent.remove_item(item)
        except ValueError:
            pass
        return self

    def get_item(self, id: str | int) -> ViewItem | None:
        if not id:
            return None
        attr = "id" if isinstance(id, int) else "custom_id"
        for item in self.items:
            for child in item.items:
                if getattr(child, attr, None) == id:
                    return child
                if hasattr(child, "get_item"):
                    if found := child.get_item(id):
                        return found
        return None

    def walk_items(self) -> Iterator[ViewItem]:
        for item in self.items:
            yield from item.walk_items()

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

    def copy_text(self) -> str:
        return "\n".join(
            text for item in self.walk_items() if (text := item.copy_text())
        )

    def refresh_component(self, component: CollapsibleComponent) -> None:
        self.underlying = component
        for item, citem in zip(self.items, component.items):
            for child, cchild in zip(item.items, citem.components):
                child.refresh_component(cchild)

    def to_component_dict(self) -> CollapsibleComponentPayload:
        self._sync_underlying()
        return super().to_component_dict()

    @classmethod
    def from_component(cls: type[C], component: CollapsibleComponent) -> C:
        items = [CollapsibleItem.from_component(item) for item in component.items]
        return cls(*items, id=component.id)

    callback = None
