"""Date, datetime and time converters, all strict.

Python's parsers are lenient: ``strptime`` reads ``"2024111"`` with ``%Y%m%d`` as
2024-11-01, and ``fromisoformat`` accepts ``"20240101"`` and ``"2024-W01-1"``. Each
converter accepts only text that formats back exactly (§6), which also guarantees
``format(parse(x)) == x``.

Without ``fmt`` the ISO form is used, as ``isoformat()`` writes it: ``2026-12-06``,
``2026-12-06T09:30:00`` (``.123456`` and ``+05:30`` when present), ``09:30:00``.
"""

from abc import abstractmethod
from datetime import date, datetime, time
from typing import override

from punchcard.converters.base import BuiltinConverter


class _Temporal[T: (date, datetime, time)](BuiltinConverter[T]):
    iso_example: str

    def __init__(self, fmt: str | None = None) -> None:
        self.fmt = fmt

    @property
    def _expected(self) -> str:
        if self.fmt is None:
            return f"expected an ISO {self.type_name} ({self.iso_example})"
        return f"expected format {self.fmt!r}"

    @override
    def parse(self, text: str) -> T:
        try:
            value = self._from_iso(text) if self.fmt is None else self._from_fmt(text, self.fmt)
        except ValueError:
            raise ValueError(self._expected) from None
        if self.format(value) != text:
            raise ValueError(self._expected)
        return value

    @override
    def format(self, value: T) -> str:
        if self.fmt is None:
            return value.isoformat()
        return value.strftime(self.fmt)

    @abstractmethod
    def _from_iso(self, text: str) -> T: ...

    @abstractmethod
    def _from_fmt(self, text: str, fmt: str) -> T: ...


class DateConverter(_Temporal[date]):
    type_name = "date"
    value_type = date
    iso_example = "YYYY-MM-DD"

    @override
    def _from_iso(self, text: str) -> date:
        return date.fromisoformat(text)

    @override
    def _from_fmt(self, text: str, fmt: str) -> date:
        return datetime.strptime(text, fmt).date()

    @override
    def accepts(self, value: object) -> bool:
        # datetime is a date subclass, but formatting one as a date silently drops the time.
        return isinstance(value, date) and not isinstance(value, datetime)


class DatetimeConverter(_Temporal[datetime]):
    type_name = "datetime"
    value_type = datetime
    iso_example = "YYYY-MM-DDTHH:MM:SS"

    @override
    def _from_iso(self, text: str) -> datetime:
        return datetime.fromisoformat(text)

    @override
    def _from_fmt(self, text: str, fmt: str) -> datetime:
        return datetime.strptime(text, fmt)


class TimeConverter(_Temporal[time]):
    type_name = "time"
    value_type = time
    iso_example = "HH:MM:SS"

    @override
    def _from_iso(self, text: str) -> time:
        return time.fromisoformat(text)

    @override
    def _from_fmt(self, text: str, fmt: str) -> time:
        return datetime.strptime(text, fmt).timetz()  # keeps a %z offset
