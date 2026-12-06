"""The shape shared by built-in converters."""

from abc import ABC, abstractmethod


class BuiltinConverter[T](ABC):
    """A built-in converter.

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
