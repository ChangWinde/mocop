"""Value rules every configuration section and dashboard write shares.

One definition each for a bounded number, a bounded integer, and visible
text, plus the ``ConfigError`` they raise. This leaf imports nothing from
Mocop, so any section parser can use it without a cycle.
"""

from __future__ import annotations

import unicodedata
from typing import TypeGuard


class ConfigError(ValueError):
    """Raised when monitor configuration is invalid."""

    code = "INVALID_CONFIG"


def is_integer(value: object) -> TypeGuard[int]:
    """A JSON integer; ``true`` is an ``int`` in Python but not a number."""
    return isinstance(value, int) and not isinstance(value, bool)


def bounded_integer(value: object, label: str, minimum: int, maximum: int) -> int:
    if not is_integer(value):
        raise ConfigError(f"{label} must be an integer")
    if not minimum <= value <= maximum:
        raise ConfigError(f"{label} must be between {minimum} and {maximum}")
    return value


def bounded_number(value: object, label: str, minimum: float, maximum: float) -> float:
    if not is_integer(value) and not isinstance(value, float):
        raise ConfigError(f"{label} must be a number")
    # Compare before converting: float() overflows on huge JSON integers. The
    # comparison also refuses NaN and the infinities.
    if not minimum <= value <= maximum:
        raise ConfigError(f"{label} must be between {minimum} and {maximum}")
    return float(value)


def has_only_visible_characters(value: str) -> bool:
    """No control, format, surrogate, private-use, or unassigned character,
    and no line or paragraph separator: text that renders as one line."""
    return not any(
        (category := unicodedata.category(character)).startswith("C")
        or category in ("Zl", "Zp")
        for character in value
    )


def is_visible_text(value: object, maximum: int, *, required: bool) -> TypeGuard[str]:
    """Visible text of at most ``maximum`` characters once stripped, and not
    blank when ``required``."""
    return (
        isinstance(value, str)
        and (bool(value.strip()) or not required)
        and len(value.strip()) <= maximum
        and has_only_visible_characters(value)
    )
