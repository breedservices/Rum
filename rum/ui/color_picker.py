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
from typing import TYPE_CHECKING

from ..components import ColorPicker as ColorPickerComponent
from ..enums import ComponentType
from .item import ModalItem

__all__ = ("ColorPicker",)

if TYPE_CHECKING:
    from ..interactions import Interaction
    from ..types.components import (
        ColorPickerComponent as ColorPickerComponentPayload,
    )


class ColorPicker(ModalItem):
    """Represents a UI Color Picker component.

    .. versionadded:: 2.8

    Parameters
    ----------
    custom_id: :class:`str` | :obj:`None`
        The ID of the color picker that gets received during an interaction.
    required: :class:`bool`
        Whether a color is required to submit the modal. Defaults to ``True``.
    default: :class:`int` | :obj:`None`
        The color that is pre-selected when the modal opens, as an RGB integer
        from ``0x000000`` to ``0xFFFFFF``.
    id: :class:`int` | :obj:`None`
        The color picker's ID.
    """

    __item_repr_attributes__: tuple[str, ...] = (
        "default",
        "required",
        "custom_id",
        "id",
    )

    def __init__(
        self,
        *,
        custom_id: str | None = None,
        required: bool = True,
        default: int | None = None,
        id: int | None = None,
    ):
        super().__init__()
        if custom_id is not None and not isinstance(custom_id, str):
            raise TypeError(
                f"expected custom_id to be str, not {custom_id.__class__.__name__}"
            )
        if custom_id is not None and (not custom_id or len(custom_id) > 100):
            raise ValueError("custom_id must be between 1 and 100 characters")
        if not isinstance(required, bool):
            raise TypeError(f"required must be bool, not {required.__class__.__name__}")
        if default is not None:
            if not isinstance(default, int) or isinstance(default, bool):
                raise TypeError(f"default must be int, not {default.__class__.__name__}")
            if not 0 <= default <= 0xFFFFFF:
                raise ValueError("default must be between 0x000000 and 0xFFFFFF")
        custom_id = os.urandom(16).hex() if custom_id is None else custom_id
        self._value: int | None = None

        self._underlying: ColorPickerComponent = self._generate_underlying(
            custom_id=custom_id,
            required=required,
            default=default,
            id=id,
        )

    def _generate_underlying(
        self,
        custom_id: str | None = None,
        required: bool | None = None,
        default: int | None = None,
        id: int | None = None,
    ) -> ColorPickerComponent:
        super()._generate_underlying(ColorPickerComponent)
        return ColorPickerComponent._raw_construct(
            type=ComponentType.color_picker,
            custom_id=custom_id or self.custom_id,
            required=required if required is not None else self.required,
            default=default if default is not None else self.default,
            id=id or self.id,
        )

    @property
    def custom_id(self) -> str:
        """The custom id that gets received during an interaction."""
        return self.underlying.custom_id

    @custom_id.setter
    def custom_id(self, value: str):
        if not isinstance(value, str):
            raise TypeError(f"custom_id must be str not {value.__class__.__name__}")
        if not value or len(value) > 100:
            raise ValueError("custom_id must be between 1 and 100 characters")
        self.underlying.custom_id = value

    @property
    def required(self) -> bool:
        """Whether a color is required to submit the modal. Defaults to ``True``."""
        return self.underlying.required

    @required.setter
    def required(self, value: bool):
        if not isinstance(value, bool):
            raise TypeError(f"required must be bool, not {value.__class__.__name__}")
        self.underlying.required = bool(value)

    @property
    def default(self) -> int | None:
        """The color that is pre-selected when the modal opens, if any."""
        return self.underlying.default

    @default.setter
    def default(self, value: int | None):
        if value is not None:
            if not isinstance(value, int) or isinstance(value, bool):
                raise TypeError(f"default must be int, not {value.__class__.__name__}")
            if not 0 <= value <= 0xFFFFFF:
                raise ValueError("default must be between 0x000000 and 0xFFFFFF")
        self.underlying.default = value

    @property
    def value(self) -> int | None:
        """The color selected by the user, or ``None`` if no color was selected
        or the modal has not been submitted yet.
        """
        return self._value

    def to_component_dict(self) -> ColorPickerComponentPayload:
        return self.underlying.to_dict()

    def refresh_state(self, data) -> None:
        self._value = data.get("value", None)

    def refresh_from_modal(
        self, interaction: Interaction, data: ColorPickerComponentPayload
    ) -> None:
        return self.refresh_state(data)

    @classmethod
    def from_component(cls, component: ColorPickerComponent) -> ColorPicker:
        return cls(
            custom_id=component.custom_id,
            required=component.required,
            default=component.default,
            id=component.id,
        )
