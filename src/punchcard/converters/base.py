"""The shape shared by converters: the public `Converter` protocol and the built-in base."""

from abc import ABC, abstractmethod
from typing import Protocol


class Converter[T](Protocol):
    """A custom converter, passed as ``Field(converter=...)``.

    `parse` gets the field text after strip and null handling, and `format` returns
    text before pad and align. Raise `ValueError` for text or a value you can't
    convert: punchcard turns it into a `ParseError` / `FormatError` that names the
    line and field. Other exceptions propagate unchanged.

    ``None`` never reaches a converter: an Optional field's null handling comes first.
    """

    def parse(self, text: str, /) -> T: ...

    def format(self, value: T, /) -> str: ...


class BuiltinConverter[T](ABC):
    """A converter punchcard applies, built-in or wrapping a custom `Converter`.

    `parse` gets text after strip/null handling; `format` returns text before pad/align.
    Both raise `ValueError` with a short reason when the input is not acceptable.
    """

    type_name: str
    """Name used in error messages, e.g. ``Decimal``."""
    value_type: type
    """Values `format` accepts. `accepts` refines this for subclass edge cases."""
    numeric: bool = False
    """Numbers right-align by default and may be zero-padded."""
    blank_is_value: bool = False
    """Blank text is a valid value (``""`` for str), even in a required field."""

    @abstractmethod
    def parse(self, text: str) -> T: ...

    @abstractmethod
    def format(self, value: T) -> str: ...

    def accepts(self, value: object) -> bool:
        return isinstance(value, self.value_type)
