"""Type -> converter resolution.

A converter turns field text (after strip and null handling) into a value, and a value
into text (before pad and align). Built-in converters raise `ValueError` with a short
reason; the record layer wraps that in a `ParseError` / `FormatError` with full context.
"""

from datetime import date
from decimal import Decimal
from typing import Any

from punchcard.converters.base import BuiltinConverter
from punchcard.converters.misc import StrConverter
from punchcard.converters.numeric import DecimalConverter, IntConverter
from punchcard.converters.temporal import DateConverter
from punchcard.fields import Field

__all__ = ["BuiltinConverter", "is_supported", "resolve"]

_SUPPORTED: tuple[type, ...] = (str, int, Decimal, date)
_NUMERIC: tuple[type, ...] = (int, Decimal)
_TEMPORAL: tuple[type, ...] = (date,)


def is_supported(tp: object) -> bool:
    """Whether `tp` has a built-in converter. Matches exact types: `bool` is not `int`."""
    return any(tp is t for t in _SUPPORTED)


def is_numeric(tp: object) -> bool:
    return any(tp is t for t in _NUMERIC)


def is_temporal(tp: object) -> bool:
    return any(tp is t for t in _TEMPORAL)


def resolve(tp: type, options: Field) -> BuiltinConverter[Any]:
    """Build the converter for a supported type. Call `is_supported` first."""
    if tp is str:
        return StrConverter()
    if tp is int:
        return IntConverter()
    if tp is Decimal:
        return DecimalConverter(options.implied_decimals)
    if tp is date:
        return DateConverter(options.fmt)
    raise AssertionError(f"no converter for {tp!r}")  # pragma: no cover
