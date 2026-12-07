"""Numeric converters: int, Decimal (with implied decimals) and float, and their signs.

Number text is ASCII digits, a single ``.`` for Decimal and float (unless
``implied_decimals`` is set), and a sign only where ``signed=`` puts one (§6). Python's
own parsers accept much more (``"1_000"``, ``"1e3"``, Unicode digits), so the text is
checked first.

Signs (``signed=``):

- ``None``: unsigned. A sign on read is an error, and so is a negative value on write.
- ``"minus"``: a leading ``-`` for negative values only, no sign for positive ones (the
  usual style in CSV files). Read accepts a leading ``-`` or plain digits and rejects
  ``+``, so every line reads and writes back the same.
- ``"leading"`` / ``"trailing"``: a ``+`` or ``-`` before / after the digits. Write
  always emits one; read also accepts plain digits, as positive.
- ``"overpunch"``: the last digit carries the sign (zoned decimal: ``{`` and ``A``-``I``
  are +0..+9, ``}`` and ``J``-``R`` are -0..-9). Write always overpunches; read also
  accepts a plain last digit, as positive.

The sign of a negative zero is kept where the type can hold it: ``Decimal("-0")`` and
``-0.0`` write as ``-0`` and ``-0.0`` (``}`` with overpunch), and read back the same.
An int has no negative zero, so ``"-0"`` reads as ``0`` and writes back as ``+0``.
"""

import math
import re
from decimal import Decimal, localcontext
from typing import Final, Literal, override

from punchcard.converters.base import BuiltinConverter

type Signed = Literal["minus", "leading", "trailing", "overpunch"]

SIGNED: Final[tuple[Signed, ...]] = ("minus", "leading", "trailing", "overpunch")

_DIGITS = re.compile(r"[0-9]+")
_DECIMAL = re.compile(r"[0-9]+(?:\.[0-9]+)?")

# Decimal arithmetic rounds to the context precision (28 digits by default). Scaling by
# implied decimals must be exact, so do it in a context that never rounds a field value.
_EXACT_PRECISION = 1_000

OVERPUNCH_POSITIVE: Final = "{ABCDEFGHI"
"""The overpunched last digit of a positive number: index is the digit."""
OVERPUNCH_NEGATIVE: Final = "}JKLMNOPQR"
"""The overpunched last digit of a negative number: index is the digit."""


def split_sign(text: str, signed: Signed | None) -> tuple[bool, str]:
    """Return ``(negative, text without its sign)``. The rest is checked by the caller.

    Raises `ValueError` with a hint for a sign the style doesn't allow at the start.
    """
    if signed is None and text[:1] in ("+", "-"):
        hint = "minus" if text[0] == "-" else "leading"
        raise ValueError(f'a sign in an unsigned field (set signed="{hint}" to allow it)')
    if signed == "minus":
        if text[:1] == "+":
            raise ValueError('a "+" sign, but signed="minus" writes positive numbers unsigned')
        if text[:1] == "-":
            return True, text[1:]
    if signed == "leading" and text[:1] in ("+", "-"):
        return text[0] == "-", text[1:]
    if signed == "trailing" and text[-1:] in ("+", "-"):
        return text[-1] == "-", text[:-1]
    if signed == "overpunch" and text:
        last = text[-1]
        if last in OVERPUNCH_POSITIVE:
            return False, text[:-1] + str(OVERPUNCH_POSITIVE.index(last))
        if last in OVERPUNCH_NEGATIVE:
            return True, text[:-1] + str(OVERPUNCH_NEGATIVE.index(last))
    return False, text


def apply_sign(negative: bool, digits: str, signed: Signed | None) -> str:
    """Add the sign to unsigned number text that ends with a digit."""
    match signed:
        case None:
            return digits
        case "minus":
            return "-" + digits if negative else digits
        case "leading":
            return ("-" if negative else "+") + digits
        case "trailing":
            return digits + ("-" if negative else "+")
        case "overpunch":
            punched = OVERPUNCH_NEGATIVE if negative else OVERPUNCH_POSITIVE
            return digits[:-1] + punched[int(digits[-1])]


class _Number[N: (int, Decimal, float)](BuiltinConverter[N]):
    numeric = True

    def __init__(self, signed: Signed | None = None) -> None:
        self.signed = signed

    @override
    def parse(self, text: str) -> N:
        negative, digits = split_sign(text, self.signed)
        value = self._parse_digits(digits)  # raises ValueError for anything but digits
        return self._negate(value) if negative else value

    @override
    def format(self, value: N) -> str:
        digits = self._format_digits(value)  # first: rejects non-finite values
        negative = self._is_negative(value)
        if negative and self.signed is None and value != 0:
            raise ValueError(
                f'negative value {value} in an unsigned field (set signed="minus" to allow it)'
            )
        return apply_sign(negative, digits, self.signed)

    def _parse_digits(self, digits: str) -> N:
        raise NotImplementedError  # pragma: no cover

    def _format_digits(self, value: N) -> str:
        """The magnitude of `value` as number text, without a sign."""
        raise NotImplementedError  # pragma: no cover

    def _negate(self, value: N) -> N:
        raise NotImplementedError  # pragma: no cover

    def _is_negative(self, value: N) -> bool:
        raise NotImplementedError  # pragma: no cover


class IntConverter(_Number[int]):
    type_name = "int"
    value_type = int

    @override
    def _parse_digits(self, digits: str) -> int:
        if not _DIGITS.fullmatch(digits):
            raise ValueError("")
        return int(digits)

    @override
    def _format_digits(self, value: int) -> str:
        return str(abs(value))

    @override
    def _negate(self, value: int) -> int:
        return -value

    @override
    def _is_negative(self, value: int) -> bool:
        return value < 0

    @override
    def accepts(self, value: object) -> bool:
        return isinstance(value, int) and not isinstance(value, bool)


class DecimalConverter(_Number[Decimal]):
    type_name = "Decimal"
    value_type = Decimal

    def __init__(self, implied_decimals: int = 0, signed: Signed | None = None) -> None:
        super().__init__(signed)
        self.implied_decimals = implied_decimals

    @override
    def _parse_digits(self, digits: str) -> Decimal:
        if self.implied_decimals:
            if not _DIGITS.fullmatch(digits):
                raise ValueError("")
            with localcontext(prec=_EXACT_PRECISION):
                return Decimal(digits).scaleb(-self.implied_decimals)
        if not _DECIMAL.fullmatch(digits):
            raise ValueError("")
        return Decimal(digits)

    @override
    def _format_digits(self, value: Decimal) -> str:
        if not value.is_finite():
            raise ValueError(f"{value} is not a finite number")
        value = value.copy_abs()  # abs() would round to the context precision
        if not self.implied_decimals:
            return format(value, "f")
        with localcontext(prec=_EXACT_PRECISION):
            scaled = value.scaleb(self.implied_decimals)
        if scaled != scaled.to_integral_value():
            raise ValueError(
                f"{value} has more than {self.implied_decimals} decimal places (no rounding)"
            )
        return str(int(scaled))

    @override
    def _negate(self, value: Decimal) -> Decimal:
        return value.copy_negate()  # exact, and keeps the sign of zero

    @override
    def _is_negative(self, value: Decimal) -> bool:
        return value.is_signed()


class FloatConverter(_Number[float]):
    """Reads plain decimal text; writes the shortest text that reads back exactly.

    That is ``repr``'s digits in positional notation, always with a decimal point:
    ``1.5``, ``3.0``, ``0.0000001`` (not ``1e-07``), ``10000000000000000.0``.
    """

    type_name = "float"
    value_type = float

    @override
    def _parse_digits(self, digits: str) -> float:
        if not _DECIMAL.fullmatch(digits):
            raise ValueError("")
        value = float(digits)
        if math.isinf(value):
            raise ValueError("too large for a float")
        return value

    @override
    def format(self, value: float) -> str:
        if not isinstance(value, float):  # an int, which type checkers allow for float
            try:
                as_float = float(value)
            except OverflowError:
                # Not the value itself: an int this large may be too long to print.
                raise ValueError("int too large for a float (no rounding)") from None
            if as_float != value:
                raise ValueError(f"{value} has no exact float value (no rounding)")
            value = as_float
        return super().format(value)

    @override
    def _format_digits(self, value: float) -> str:
        if not math.isfinite(value):
            raise ValueError(f"{value} is not a finite number")
        text = format(Decimal(repr(abs(value))), "f")  # no exponent, shortest digits
        return text if "." in text else text + ".0"

    @override
    def _negate(self, value: float) -> float:
        return -value

    @override
    def _is_negative(self, value: float) -> bool:
        return math.copysign(1.0, value) < 0

    @override
    def accepts(self, value: object) -> bool:
        # Type checkers accept an int for float (PEP 484's numeric tower), so do we;
        # it is written as a float ("3.0"). bool is refused, as everywhere.
        return isinstance(value, (float, int)) and not isinstance(value, bool)
