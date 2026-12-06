"""Date converters. Milestone 3 adds datetime and time here, with the same strict check."""

from datetime import date, datetime
from typing import override

from punchcard.converters.base import BuiltinConverter


class DateConverter(BuiltinConverter[date]):
    type_name = "date"
    value_type = date

    def __init__(self, fmt: str | None = None) -> None:
        self.fmt = fmt

    @property
    def _expected(self) -> str:
        return (
            "expected an ISO date (YYYY-MM-DD)"
            if self.fmt is None
            else (f"expected format {self.fmt!r}")
        )

    @override
    def parse(self, text: str) -> date:
        try:
            if self.fmt is None:
                value = date.fromisoformat(text)
            else:
                value = datetime.strptime(text, self.fmt).date()
        except ValueError:
            raise ValueError(self._expected) from None
        # Strict (§6): the parsers are lenient. strptime reads "2024111" with %Y%m%d as
        # 2024-11-01, and fromisoformat accepts "20240101" and "2024-W01-1". Accept only
        # text that formats back exactly, which also guarantees format(parse(x)) == x.
        if self.format(value) != text:
            raise ValueError(self._expected)
        return value

    @override
    def format(self, value: date) -> str:
        if self.fmt is None:
            return value.isoformat()
        return value.strftime(self.fmt)

    @override
    def accepts(self, value: object) -> bool:
        # datetime is a date subclass, but formatting one as a date silently drops the time.
        return isinstance(value, date) and not isinstance(value, datetime)
