"""Exception hierarchy.

```
PunchcardError
├── SchemaError    definition-time problems
├── ParseError     read-time problems
├── FormatError    write-time problems
└── ErrorGroup     every ParseError of a read with errors="collect"
```
"""

from collections.abc import Sequence
from typing import Any, Self, override


class PunchcardError(Exception):
    """Base class for every error punchcard raises."""


class SchemaError(PunchcardError):
    """A record definition is invalid. Raised when a `Record` subclass is defined."""


class _RecordError(PunchcardError):
    """Shared shape of `ParseError` and `FormatError`: a reason plus where it happened."""

    reason: str
    line_no: int | None
    field: str | None
    columns: tuple[int, int] | None
    column_index: int | None
    raw: str | None
    record_type: type | None

    def __init__(
        self,
        reason: str,
        *,
        line_no: int | None = None,
        field: str | None = None,
        columns: tuple[int, int] | None = None,
        column_index: int | None = None,
        raw: str | None = None,
        record_type: type | None = None,
    ) -> None:
        self.reason = reason
        self.line_no = line_no
        self.field = field
        self.columns = columns
        self.column_index = column_index
        self.raw = raw
        self.record_type = record_type
        super().__init__(self._message())

    def _message(self) -> str:
        where: list[str] = []
        if self.line_no is not None:
            where.append(f"line {self.line_no}")
        if self.field is not None:
            location = f"field {self.field!r}"
            if self.columns is not None:
                location += f" (cols {self.columns[0]}-{self.columns[1]})"
            elif self.column_index is not None:
                location += f" (column {self.column_index})"
            where.append(location)
        if not where:
            return self.reason
        return f"{', '.join(where)}: {self.reason}"

    def with_context(self, *, line_no: int | None = None) -> Self:
        """Return a copy of this error with `line_no` filled in."""
        return type(self)(
            self.reason,
            line_no=line_no,
            field=self.field,
            columns=self.columns,
            column_index=self.column_index,
            raw=self.raw,
            record_type=self.record_type,
        )

    def __reduce__(self) -> tuple[Any, ...]:
        # The keyword-only attributes are not in ``self.args``; rebuild from them so the
        # error survives pickling (multiprocessing, logging handlers, ...).
        return (_rebuild, (type(self), self.reason, self._context()))

    def _context(self) -> dict[str, Any]:
        return {
            "line_no": self.line_no,
            "field": self.field,
            "columns": self.columns,
            "column_index": self.column_index,
            "raw": self.raw,
            "record_type": self.record_type,
        }


def _rebuild(cls: type[_RecordError], reason: str, context: dict[str, Any]) -> _RecordError:
    return cls(reason, **context)


class ParseError(_RecordError):
    """A line could not be turned into a record.

    ``str(error)`` is one readable line, for example::

        line 1043, field 'amount' (cols 18-27): could not parse '00012A4567' as Decimal
    """


class FormatError(_RecordError):
    """A record could not be turned into a line."""


class ErrorGroup(PunchcardError, ExceptionGroup[ParseError]):
    """Every `ParseError` from a read with ``errors="collect"``, raised at the end.

    It is both a `PunchcardError` and an `ExceptionGroup`, so ``except PunchcardError``
    and ``except* ParseError`` both catch it. Splitting it (as ``except*`` does) keeps
    the parts `ErrorGroup` instances.
    """

    @override
    @property
    @override
    def exceptions(self) -> tuple[ParseError, ...]:
        """The errors, in line order. An `ErrorGroup` never nests another group."""
        return super().exceptions  # type: ignore[return-value]

    # typeshed types derive() as generic over any exception; ours only holds ParseErrors.
    def derive(self, excs: Sequence[ParseError], /) -> "ErrorGroup":  # type: ignore[override]
        return ErrorGroup(self.message, excs)
