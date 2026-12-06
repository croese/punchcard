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
    """Fixed only. One character. Default ``" "``; numbers may use ``"0"``."""
    implied_decimals: int = 0
    """Decimal only: ``"0001234"`` with 2 reads as ``Decimal("12.34")``."""
    null_values: tuple[str, ...] = ("",)
    """Optional fields only: stripped values that read as ``None``.

    Required fields ignore it. Blank text in a required ``str`` field reads as ``""``;
    a blank required field of another type takes the dataclass default, or is a
    `ParseError` when there is none.
    """
    strip: bool = True
    """Strip pad characters on read."""
    const: bool = False
    """The value must equal the dataclass default, on read and on write."""
