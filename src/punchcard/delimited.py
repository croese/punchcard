"""Delimited records (CSV, TSV, pipe, ...), read and written with the `csv` module."""

import csv
import dataclasses
import io
from collections.abc import Generator, Iterable, Iterator
from contextlib import closing
from typing import Any, override

from punchcard.errors import FormatError, ParseError, SchemaError
from punchcard.io import Source, Writable, iter_lines, strip_terminator
from punchcard.layouts import Delimited, dialect
from punchcard.schema import USE_DEFAULT, CompiledField, FieldProblem, FieldSpec, Schema

_FIXED_ONLY = ("start", "end", "align", "pad")


@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class DelimitedField(CompiledField):
    column: str
    """Header name: `Field.column`, or the field name."""
    position: int
    """0-based column in declared order (where `parse`, `format` and `write` put it)."""


@dataclasses.dataclass(frozen=True, slots=True)
class _Columns:
    """Where each field's value is in a row."""

    width: int
    """Cells a row must have (more is an error unless extra_columns="ignore")."""
    index: tuple[int | None, ...]
    """Per field, its 0-based cell; ``None`` when the header lacks it (use the default)."""


class _Unquoted(str):
    """Text that csv's QUOTE_NONNUMERIC writes unquoted, like a number.

    The writer leaves a value unquoted when it looks numeric to Python (it has
    ``__float__``); it then writes ``str(value)``, which is this exact text.
    """

    __slots__ = ()

    def __float__(self) -> float:  # pragma: no cover - csv checks for it, never calls it
        return float(self)


class _LineTracker(Iterator[str]):
    """Feeds lines to `csv.reader` and remembers which ones each record came from.

    A quoted value may span several physical lines, so `take` reports the first line
    number of a record and its full text, for error messages.
    """

    def __init__(self, lines: Iterator[tuple[int, str]]) -> None:
        self._lines = lines
        self._taken: list[tuple[int, str]] = []

    @override
    def __next__(self) -> str:
        line_no, line = next(self._lines)
        self._taken.append((line_no, line))
        return line

    def take(self) -> tuple[int, str]:
        """The first line number and full text of the lines read since the last call.

        Only called after csv has read at least one line (for a row or an error).
        """
        taken, self._taken = self._taken, []
        return taken[0][0], strip_terminator("".join(line for _, line in taken))


class DelimitedSchema[T](Schema[T]):
    layout: Delimited

    def __init__(
        self, record_type: type[T], layout: Delimited, fields: list[DelimitedField]
    ) -> None:
        super().__init__(record_type, layout)
        self.fields = tuple(fields)
        self._positional = _Columns(len(fields), tuple(range(len(fields))))
        self.read_dialect = dialect(layout, write=False)
        self._write_dialect = dialect(layout, write=True)

    @property
    @override
    def length(self) -> None:
        return None

    @override
    def gaps(self) -> list[tuple[int, int]]:
        return []

    # -- reading ---------------------------------------------------------------------

    @override
    def read(self, source: Source, encoding: str, skip_blank: bool) -> Generator[T | ParseError]:
        columns = self._positional
        expect_header = self.layout.header
        rows = iter_rows(
            source, encoding, self.read_dialect, skip_blank=skip_blank, strip_bom=expect_header
        )
        with closing(rows):
            for row in rows:
                if expect_header:
                    if row.cells == []:
                        continue  # the header is the first non-empty row
                    columns = self._match_header(self._cells(row), row.raw, row.line_no)
                    expect_header = False
                    continue
                yield self.parse_row(row, columns)

    def parse_row(self, row: "Row", columns: "_Columns | None" = None) -> T | ParseError:
        """Parse one row from `iter_rows`; a bad row gives its `ParseError`."""
        try:
            return self._parse_row(
                self._cells(row), columns or self._positional, row.raw, row.line_no
            )
        except ParseError as error:
            return error

    def _cells(self, row: "Row") -> list[str]:
        """The row's cells; raises the `ParseError` for a malformed one."""
        if isinstance(row.cells, csv.Error):
            raise self._line_error(
                f"malformed line: {row.cells}", row.raw, row.line_no
            ) from row.cells
        return row.cells or [""]  # an empty line, kept by skip_blank=False

    @override
    def parse(self, line: str, *, line_no: int | None = None) -> T:
        raw = strip_terminator(line)
        try:
            rows = list(csv.reader(io.StringIO(line, newline=""), self.read_dialect))
        except csv.Error as exc:
            raise self._line_error(f"malformed line: {exc}", raw, line_no) from exc
        if len(rows) > 1:
            raise self._line_error(f"the line holds {len(rows)} records, expected 1", raw, line_no)
        row = rows[0] if rows and rows[0] else [""]
        return self._parse_row(row, self._positional, raw, line_no)

    def _parse_row(self, row: list[str], columns: _Columns, raw: str, line_no: int | None) -> T:
        if len(row) < columns.width or (
            len(row) > columns.width and self.layout.extra_columns == "error"
        ):
            raise self._line_error(
                f"expected {columns.width} columns, got {len(row)}", raw, line_no
            )
        kwargs: dict[str, Any] = {}
        for f, index in zip(self.fields, columns.index, strict=True):
            if index is None:
                continue  # not in this file's header: the default applies
            cell = row[index]
            try:
                value = f.to_value(cell.strip() if f.options.strip else cell, cell)
            except FieldProblem as problem:
                raise self._field_error(
                    ParseError, problem.reason, f, index, cell, line_no
                ) from problem.__cause__
            if value is not USE_DEFAULT:
                kwargs[f.name] = value
        return self.build(kwargs, raw, line_no)

    def _match_header(self, row: list[str], raw: str, line_no: int | None) -> _Columns:
        mode = self.layout.header_match
        if mode == "ignore":
            return self._positional
        names = [cell.strip() for cell in row]
        expected = [f.column for f in self.fields]
        if mode == "exact":
            if names != expected:
                raise self._line_error(
                    f"header {names!r} does not match the expected columns {expected!r}",
                    raw,
                    line_no,
                )
            return self._positional

        seen: set[str] = set()
        for name in names:
            if name in seen:
                raise self._line_error(
                    f"column {name!r} appears more than once in the header", raw, line_no
                )
            seen.add(name)
        unknown = [name for name in names if name not in expected]
        if unknown and self.layout.extra_columns == "error":
            raise self._line_error(f"unexpected {_columns(unknown)} in the header", raw, line_no)
        missing = [f.column for f in self.fields if f.column not in seen and not f.has_default]
        if missing:
            raise self._line_error(f"the header is missing {_columns(missing)}", raw, line_no)
        return _Columns(
            len(names),
            tuple(names.index(f.column) if f.column in seen else None for f in self.fields),
        )

    # -- writing ---------------------------------------------------------------------

    @override
    def write(self, out: Writable, records: Iterable[object], newline: str) -> int:
        if self.layout.header:
            out.write(self._join([f.column for f in self.fields], None) + newline)
        return super().write(out, records, newline)

    @override
    def format(self, obj: object, *, line_no: int | None = None) -> str:
        self.check_instance(obj, line_no)
        nonnumeric = self.layout.quoting == "nonnumeric"
        cells: list[str] = []
        for f in self.fields:
            try:
                text = f.to_text(getattr(obj, f.name))
            except FieldProblem as problem:
                raise self._field_error(
                    FormatError, problem.reason, f, f.position, None, line_no
                ) from problem.__cause__
            text = "" if text is None else text
            self._check_writable(f, text, line_no)
            cells.append(_Unquoted(text) if nonnumeric and f.converter.numeric else text)
        return self._join(cells, line_no)

    def _check_writable(self, f: DelimitedField, text: str, line_no: int | None) -> None:
        """With quoting="none" and no escapechar, some characters can't be written."""
        layout = self.layout
        if layout.quoting != "none" or layout.escapechar is not None:
            return
        for char in (layout.sep, layout.quotechar, "\r", "\n"):
            if char is not None and char in text:
                raise self._field_error(
                    FormatError,
                    f"{text!r} contains {char!r}, which quoting='none' can't write "
                    "without an escapechar",
                    f,
                    f.position,
                    text,
                    line_no,
                )

    def _join(self, cells: list[str], line_no: int | None) -> str:
        buffer = io.StringIO()
        try:
            csv.writer(buffer, self._write_dialect).writerow(cells)
        except csv.Error as exc:
            raise FormatError(
                f"cannot write the record: {exc}", line_no=line_no, record_type=self.record_type
            ) from exc
        return buffer.getvalue().removesuffix("\r\n")

    # -- errors ----------------------------------------------------------------------

    def _line_error(self, reason: str, raw: str, line_no: int | None) -> ParseError:
        return ParseError(reason, line_no=line_no, raw=raw, record_type=self.record_type)

    def _field_error[E: (ParseError, FormatError)](
        self,
        kind: type[E],
        reason: str,
        f: DelimitedField,
        index: int,
        raw: str | None,
        line_no: int | None,
    ) -> E:
        return kind(
            reason,
            line_no=line_no,
            field=f.name,
            column_index=index + 1,
            raw=raw,
            record_type=self.record_type,
        )


@dataclasses.dataclass(frozen=True, slots=True)
class Row:
    """One record's cells from `iter_rows`, with where it came from."""

    line_no: int
    """The first physical line of the record."""
    raw: str
    """The record's full text, without the final line ending."""
    cells: list[str] | csv.Error
    """``[]`` for an empty line; the `csv.Error` for a malformed record."""


def iter_rows(
    source: Source,
    encoding: str,
    read_dialect: type[csv.Dialect],
    *,
    skip_blank: bool,
    strip_bom: bool,
) -> Generator[Row]:
    """Split `source` into rows with `csv`, remembering each row's lines.

    A malformed record is yielded with its error rather than raised, and reading goes
    on with the next line: `csv` starts each record afresh.
    """
    with closing(iter_lines(source, encoding)) as lines:
        tracker = _LineTracker(_strip_bom(lines) if strip_bom else lines)
        reader = csv.reader(tracker, read_dialect)
        while True:
            cells: list[str] | csv.Error
            try:
                cells = next(reader)
            except StopIteration:
                return
            except csv.Error as exc:
                cells = exc
            line_no, raw = tracker.take()
            if cells == [] and skip_blank:
                continue
            yield Row(line_no, raw, cells)


def _strip_bom(lines: Iterator[tuple[int, str]]) -> Generator[tuple[int, str]]:
    """Drop a byte-order mark from the first line, so the header matches whatever the
    source (a caller-opened file may not have used ``utf-8-sig``).

    Done before `csv` sees the line: after it, a BOM before a quoted first cell would
    leave the quotes in the cell text.
    """
    for line_no, line in lines:
        yield line_no, line.removeprefix("\ufeff") if line_no == 1 else line


def _columns(names: list[str]) -> str:
    noun = "column" if len(names) == 1 else "columns"
    return f"{noun} {', '.join(repr(n) for n in names)}"


# -- compiling ---------------------------------------------------------------------------


def compile_delimited[T](
    cls: type[T], layout: Delimited, specs: list[FieldSpec]
) -> DelimitedSchema[T]:
    fields: list[DelimitedField] = []
    by_column: dict[str, str] = {}
    for position, spec in enumerate(specs):
        owner = f"{cls.__name__}.{spec.name}"
        for option in _FIXED_ONLY:
            if getattr(spec.options, option) is not None:
                raise SchemaError(
                    f"{owner}: {option} is for Fixed records only; a Delimited field's "
                    "column is its position in the class"
                )
        column = spec.options.column if spec.options.column is not None else spec.name
        if not isinstance(column, str) or not column or column != column.strip():
            raise SchemaError(
                f"{owner}: column must be a non-empty name without surrounding spaces, "
                f"got {column!r}"
            )
        if column in by_column:
            raise SchemaError(
                f"{cls.__name__}: fields {by_column[column]!r} and {spec.name!r} "
                f"both use column {column!r}"
            )
        if layout.header:
            _check_header_name(owner, column, layout)
        by_column[column] = spec.name
        fields.append(DelimitedField(**spec.common(), column=column, position=position))
    return DelimitedSchema(cls, layout, fields)


def _check_header_name(owner: str, column: str, layout: Delimited) -> None:
    """With quoting="none" and no escapechar, the header row couldn't be written."""
    if layout.quoting != "none" or layout.escapechar is not None:
        return
    for char in (layout.sep, layout.quotechar, "\r", "\n"):
        if char is not None and char in column:
            raise SchemaError(
                f"{owner}: column {column!r} contains {char!r}, which quoting='none' can't "
                "write in the header without an escapechar"
            )
