"""Text-like converters: str, bool, enums and ``Literal``."""

import enum
from collections.abc import Iterable
from typing import Any, override

from punchcard.converters.base import BuiltinConverter
from punchcard.converters.numeric import IntConverter, Signed


class StrConverter(BuiltinConverter[str]):
    type_name = "str"
    value_type = str
    blank_is_value = True

    @override
    def parse(self, text: str) -> str:
        return text

    @override
    def format(self, value: str) -> str:
        return value


class BoolConverter(BuiltinConverter[bool]):
    """Reads any of `true_values` / `false_values`, ignoring case; writes the first of each."""

    type_name = "bool"
    value_type = bool

    def __init__(self, true_values: tuple[str, ...], false_values: tuple[str, ...]) -> None:
        self.true_values = true_values
        self.false_values = false_values
        self._lookup = {v.casefold(): True for v in true_values} | {
            v.casefold(): False for v in false_values
        }

    @override
    def parse(self, text: str) -> bool:
        try:
            return self._lookup[text.casefold()]
        except KeyError:
            expected = _listed(self.true_values + self.false_values)
            raise ValueError(f"expected one of {expected} (any case)") from None

    @override
    def format(self, value: bool) -> str:
        return self.true_values[0] if value else self.false_values[0]


class _Choice(BuiltinConverter[Any]):
    """A value from a fixed set, written as its str or int text.

    Choices are all str (matched exactly, case-sensitive) or all int. Int text follows
    the int rules, `signed` included: ASCII digits, leading zeros allowed on read
    (``"01"`` is 1). Int choices are numeric, so they right-align and may be zero-padded.
    """

    def __init__(self, values: Iterable[str | int], signed: Signed | None = None) -> None:
        self.values = tuple(values)
        self.numeric = isinstance(self.values[0], int)
        self._int = IntConverter(signed) if self.numeric else None

    @override
    def parse(self, text: str) -> Any:
        key: str | int = text
        if self._int is not None:
            try:
                key = self._int.parse(text)
            except ValueError:
                raise ValueError(self._expected) from None
        if key not in self.values:
            raise ValueError(self._expected)
        return self._from_value(key)

    @override
    def format(self, value: Any) -> str:
        key = self._to_value(value)
        return str(key) if self._int is None else self._int.format(key)  # type: ignore[arg-type]

    @property
    def _expected(self) -> str:
        return f"expected one of {_listed(self.values)}"

    def _from_value(self, key: str | int) -> Any:
        return key

    def _to_value(self, value: Any) -> str | int:
        return value  # type: ignore[no-any-return]


class EnumConverter(_Choice):
    """An `enum.Enum` member, read and written by its value."""

    def __init__(self, enum_type: type[enum.Enum], signed: Signed | None = None) -> None:
        super().__init__((member.value for member in enum_type), signed)
        self.enum_type = enum_type
        self.type_name = enum_type.__name__
        self.value_type = enum_type

    @override
    def _from_value(self, key: str | int) -> Any:
        return self.enum_type(key)

    @override
    def _to_value(self, value: Any) -> str | int:
        return value.value  # type: ignore[no-any-return]


class LiteralConverter(_Choice):
    """One of a ``Literal[...]``'s values, written as-is."""

    def __init__(self, values: tuple[str | int, ...], signed: Signed | None = None) -> None:
        super().__init__(values, signed)
        self.type_name = f"Literal[{', '.join(repr(v) for v in values)}]"
        self.value_type = int if self.numeric else str

    @override
    def accepts(self, value: object) -> bool:
        # `in` alone would accept True for Literal[1] (True == 1); check the type too.
        return type(value) is self.value_type and value in self.values


def _listed(values: Iterable[object]) -> str:
    return ", ".join(repr(v) for v in values)
