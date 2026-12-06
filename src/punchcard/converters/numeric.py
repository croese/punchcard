"""Numeric converters: int, and Decimal with optional implied decimals (Decimal only).

Milestone 1 fields are unsigned: reading rejects a sign character and writing rejects
negative values. Explicit signs and overpunch arrive with the `signed` option.
"""

import re
from decimal import Decimal, localcontext
from typing import override

from punchcard.converters.base import BuiltinConverter

_DIGITS = re.compile(r"[0-9]+")
_DECIMAL = re.compile(r"[0-9]+(?:\.[0-9]+)?")

# Decimal arithmetic rounds to the context precision (28 digits by default). Scaling by
# implied decimals must be exact, so do it in a context that never rounds a field value.
_EXACT_PRECISION = 1_000


class IntConverter(BuiltinConverter[int]):
    type_name = "int"
    value_type = int
    numeric = True

    @override
    def parse(self, text: str) -> int:
        if not _DIGITS.fullmatch(text):
            raise ValueError("")
        return int(text)

    @override
    def format(self, value: int) -> str:
        if value < 0:
            raise ValueError(f"negative value {value} in an unsigned field")
        return str(value)

    @override
    def accepts(self, value: object) -> bool:
        return isinstance(value, int) and not isinstance(value, bool)


class DecimalConverter(BuiltinConverter[Decimal]):
    type_name = "Decimal"
    value_type = Decimal
    numeric = True

    def __init__(self, implied_decimals: int = 0) -> None:
        self.implied_decimals = implied_decimals

    @override
    def parse(self, text: str) -> Decimal:
        if self.implied_decimals:
            if not _DIGITS.fullmatch(text):
                raise ValueError("")
            with localcontext(prec=_EXACT_PRECISION):
                return Decimal(text).scaleb(-self.implied_decimals)
        if not _DECIMAL.fullmatch(text):
            raise ValueError("")
        return Decimal(text)

    @override
    def format(self, value: Decimal) -> str:
        if not value.is_finite():
            raise ValueError(f"{value} is not a finite number")
        if value < 0:
            raise ValueError(f"negative value {value} in an unsigned field")
        value = value.copy_abs()  # "-0" is not negative but prints a sign; abs() would round
        if not self.implied_decimals:
            return format(value, "f")
        with localcontext(prec=_EXACT_PRECISION):
            scaled = value.scaleb(self.implied_decimals)
        if scaled != scaled.to_integral_value():
            raise ValueError(
                f"{value} has more than {self.implied_decimals} decimal places (no rounding)"
            )
        return str(int(scaled))
