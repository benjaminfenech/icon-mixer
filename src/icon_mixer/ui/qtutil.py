"""Small helpers for crossing the Python/Qt boundary safely."""

from __future__ import annotations

from enum import Enum
from typing import TypeVar

from PySide6.QtWidgets import QComboBox

E = TypeVar("E", bound=Enum)


def combo_enum(combo: QComboBox, enum_type: type[E], default: E) -> E:
    """Read an enum back out of a combo box's item data.

    PySide stores the data as a ``QVariant``, and a ``str``-subclass enum comes
    back out as a plain ``str`` — which then fails every ``is`` comparison
    against the enum member. Converting here keeps real enum members (which are
    singletons, so identity checks work again) everywhere else in the app.
    """
    raw = combo.currentData()
    if isinstance(raw, enum_type):
        return raw
    try:
        return enum_type(raw)
    except (ValueError, TypeError):
        return default
