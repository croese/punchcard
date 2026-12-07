"""Type -> converter resolution.

A converter turns field text (after strip and null handling) into a value, and a value
into text (before pad and align). Converters raise `ValueError` with a short reason;
the record layer wraps that in a `ParseError` / `FormatError` with full context.
"""

import enum
from datetime import date, datetime, time
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Literal, TypeGuard, get_args, get_origin, override

from punchcard.converters.base import BuiltinConverter, Converter
from punchcard.converters.misc import BoolConverter, EnumConverter, LiteralConverter, StrConverter
from punchcard.converters.numeric import (
    SIGNED,
    DecimalConverter,
    FloatConverter,
    IntConverter,
    Signed,
)
from punchcard.converters.temporal import DateConverter, DatetimeConverter, TimeConverter

if TYPE_CHECKING:  # fields.py imports Converter from this package
    from punchcard.fields import Field

__all__ = [
    "SIGNED",
    "BuiltinConverter",
    "Converter",
    "Signed",
    "choice_problem",
    "choice_values",
    "is_supported",
    "is_temporal",
    "resolve",
    "takes_signed",
]

_PLAIN: tuple[type, ...] = (str, int, Decimal, float, bool, date, datetime, time)
_TEMPORAL: tuple[type, ...] = (date, datetime, time)
_NUMERIC: tuple[type, ...] = (int, Decimal, float)

SUPPORTED_NAMES = "str, int, Decimal, float, bool, date, datetime, time, an Enum or a Literal"


def is_supported(tp: object) -> bool:
    """Whether `tp` has a built-in converter. Matches exact types: `bool` is not `int`."""
    return any(tp is t for t in _PLAIN) or _is_enum(tp) or _is_literal(tp)


def is_temporal(tp: object) -> bool:
    return any(tp is t for t in _TEMPORAL)


def choice_values(tp: object) -> tuple[Any, ...] | None:
    """The values of an Enum or Literal type, or ``None`` for any other type."""
    if _is_enum(tp):
        return tuple(member.value for member in tp)
    if _is_literal(tp):
        return get_args(tp)
    return None


def takes_signed(tp: object) -> bool:
    """Types that take ``signed=``: numbers, and an Enum or Literal of int values."""
    if any(tp is t for t in _NUMERIC):
        return True
    values = choice_values(tp)
    return values is not None and choice_problem(tp) is None and isinstance(values[0], int)


def choice_problem(tp: object) -> str | None:
    """Why an Enum or Literal can't be converted, or ``None`` if it can."""
    values = choice_values(tp)
    if values is None:
        return None
    if _is_enum(tp):
        what = f"{tp.__name__} values"
        if not values:
            return f"enum {tp.__name__} has no members"
    else:
        what = "Literal values"
    if all(isinstance(v, str) for v in values):
        return None
    if all(isinstance(v, int) and not isinstance(v, bool) for v in values):
        return None
    return f"{what} must be all str or all int, got {', '.join(repr(v) for v in values)}"


def resolve(tp: Any, options: "Field") -> BuiltinConverter[Any]:
    """Build the converter for a field. Call `is_supported` first, unless it has one."""
    if options.converter is not None:
        return CustomConverter(options.converter, tp)
    if tp is str:
        return StrConverter()
    if tp is int:
        return IntConverter(options.signed)
    if tp is Decimal:
        return DecimalConverter(options.implied_decimals, options.signed)
    if tp is float:
        return FloatConverter(options.signed)
    if tp is bool:
        return BoolConverter(options.true_values, options.false_values)
    if tp is date:
        return DateConverter(options.fmt)
    if tp is datetime:
        return DatetimeConverter(options.fmt)
    if tp is time:
        return TimeConverter(options.fmt)
    if _is_enum(tp):
        return EnumConverter(tp, options.signed)
    if _is_literal(tp):
        return LiteralConverter(get_args(tp), options.signed)
    raise AssertionError(f"no converter for {tp!r}")  # pragma: no cover


class CustomConverter(BuiltinConverter[Any]):
    """Adapts a user's `Converter` to the built-in shape.

    Values aren't type-checked before `format` (the converter decides what it accepts),
    but its result must be a str. Blank text in a required field follows the §6 rule
    for the annotated type: passed to the converter for ``str``, otherwise the field's
    default applies (or it's an error), as for built-in types.
    """

    value_type = object

    def __init__(self, converter: Converter[Any], tp: Any) -> None:
        self.converter = converter
        self.type_name = getattr(tp, "__name__", None) or repr(tp)
        self.blank_is_value = tp is str

    @override
    def parse(self, text: str) -> Any:
        return self.converter.parse(text)

    @override
    def format(self, value: Any) -> str:
        text = self.converter.format(value)
        if not isinstance(text, str):
            raise ValueError(f"the converter returned {type(text).__name__}, expected str")
        return text


def _is_enum(tp: object) -> TypeGuard[type[enum.Enum]]:
    return isinstance(tp, type) and issubclass(tp, enum.Enum)


def _is_literal(tp: object) -> bool:
    return get_origin(tp) is Literal
