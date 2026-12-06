"""Date converters. Milestone 3 adds datetime and time here."""

from datetime import date, datetime
from typing import override

from punchcard.converters.base import BuiltinConverter


class DateConverter(BuiltinConverter[date]):
    type_name = "date"
    value_type = date

    def __init__(self, fmt: str | None = None) -> None:
        self.fmt = fmt

    @override
    def parse(self, text: str) -> date:
        if self.fmt is None:
            try:
                return date.fromisoformat(text)
            except ValueError:
                raise ValueError("expected an ISO date (YYYY-MM-DD)") from None
        try:
            return datetime.strptime(text, self.fmt).date()
        except ValueError:
            raise ValueError(f"expected format {self.fmt!r}") from None

    @override
    def format(self, value: date) -> str:
        if self.fmt is None:
            return value.isoformat()
        return value.strftime(self.fmt)

    @override
    def accepts(self, value: object) -> bool:
        # datetime is a date subclass, but formatting one as a date silently drops the time.
        return isinstance(value, date) and not isinstance(value, datetime)
