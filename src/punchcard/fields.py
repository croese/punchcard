"""`Field`: per-field options, attached with ``typing.Annotated``."""

from dataclasses import KW_ONLY, dataclass
from typing import Literal

type Align = Literal["left", "right"]


@dataclass(frozen=True, slots=True)
class Field:
    """Options for one record field.

    Attach it with ``Annotated[T, Field(...)]``. Positions are 1-based and inclusive,
    so ``Field(18, 27)`` is the ten characters a spec calls "columns 18-27".

    Options are checked when the `Record` subclass is defined, not here, so that the
    error can name the class and field.
    """

    start: int | None = None
    """Fixed only: first column, 1-based."""
    end: int | None = None
    """Fixed only: last column, 1-based and inclusive."""
    _: KW_ONLY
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
    """Fixed: on read, strip pad characters from the padded side only.

    That is trailing pad for left-aligned fields and leading pad for right-aligned
    ones. Pad characters at the padded edge of text therefore don't survive a round
    trip: ``"ab "`` in a left-aligned field reads back as ``"ab"``. Leading spaces in
    left-aligned text are kept. ``strip=False`` keeps the raw field text, padding
    included.
    """
    const: bool = False
    """The value must equal the dataclass default, on read and on write."""
