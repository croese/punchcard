"""Text converters. Milestone 3 adds bool, enum, and Literal here."""

from typing import override

from punchcard.converters.base import BuiltinConverter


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
