"""`Field`: per-field options, attached with ``typing.Annotated``, and reading them back."""

from dataclasses import KW_ONLY, dataclass
from types import NoneType, UnionType
from typing import Annotated, Any, Literal, TypeAliasType, Union, get_args, get_origin

from punchcard.errors import SchemaError

type Align = Literal["left", "right"]


@dataclass(frozen=True, slots=True)
class Field:
    """Options for one record field.

    Attach it with ``Annotated[T, Field(...)]``. In a `Fixed` record, positions are
    1-based and inclusive, so ``Field(18, 27)`` is the ten characters a spec calls
    "columns 18-27". In a `Delimited` record, columns follow the field order and
    positions are not allowed; a field needs a `Field` only to change an option.

    Options are checked when the `Record` subclass is defined, not here, so that the
    error can name the class and field.
    """

    start: int | None = None
    """Fixed only: first column, 1-based."""
    end: int | None = None
    """Fixed only: last column, 1-based and inclusive."""
    _: KW_ONLY
    column: str | None = None
    """Delimited only: the header name. Default: the field name."""
    fmt: str | None = None
    """`strftime` / `strptime` format for dates. ISO 8601 when omitted."""
    align: Align | None = None
    """Fixed only. Default: left for text and dates, right for numbers."""
    pad: str | None = None
    """Fixed only. One character. Default ``" "``; numbers may use ``"0"``.

    A ``str`` field with any other pad must set ``strip=False``: stripping a pad such
    as ``"0"`` would also delete zeros that belong to the text.
    """
    implied_decimals: int = 0
    """Decimal only: ``"0001234"`` with 2 reads as ``Decimal("12.34")``."""
    null_values: tuple[str, ...] = ("",)
    """Optional fields only: stripped values that read as ``None``.

    Required fields ignore it. Blank text in a required ``str`` field reads as ``""``;
    a blank required field of another type takes the dataclass default, or is a
    `ParseError` when there is none.
    """
    strip: bool = True
    """On read, strip padding (Fixed) or surrounding whitespace (Delimited).

    Delimited: ``" ab "`` reads back as ``"ab"``, quoted or not. ``strip=False`` keeps
    the text exactly as the file has it.

    Fixed: strip pad characters from the padded side only.

    That is trailing pad for left-aligned fields and leading pad for right-aligned
    ones. Pad characters at the padded edge of text therefore don't survive a round
    trip: ``"ab "`` in a left-aligned field reads back as ``"ab"``. Leading spaces in
    left-aligned text are kept. ``strip=False`` keeps the raw field text, padding
    included.
    """
    const: bool = False
    """The value must equal the dataclass default, on read and on write."""


def unwrap(owner: str, annotation: Any) -> tuple[Any, Field | None, bool]:
    """Peel type aliases, ``Annotated`` and ``| None`` off a field annotation.

    Returns the bare type, the `Field` found (if any), and whether ``None`` is allowed.
    `owner` (``"Class.field"``) prefixes error messages.
    """
    options: Field | None = None
    optional = False
    tp = annotation
    while True:
        if isinstance(tp, TypeAliasType):
            tp = tp.__value__
        elif get_origin(tp) is Annotated:
            found = [m for m in tp.__metadata__ if isinstance(m, Field)]
            if len(found) > 1 or (found and options is not None):
                raise SchemaError(f"{owner}: more than one Field(...) in the annotation")
            if found:
                options = found[0]
            tp = get_args(tp)[0]
        elif get_origin(tp) in (Union, UnionType) and NoneType in get_args(tp):
            rest = [a for a in get_args(tp) if a is not NoneType]
            if len(rest) != 1:
                return tp, options, optional  # a real union: reported as unsupported
            optional = True
            tp = rest[0]
        else:
            return tp, options, optional
