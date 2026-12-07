"""`MultiRecord`: files that mix record types, such as header / detail / trailer."""

import dataclasses
from collections.abc import Generator, Iterable, Mapping
from contextlib import closing
from typing import Final, Literal

from punchcard.delimited import DelimitedSchema, iter_rows
from punchcard.errors import FormatError, ParseError, SchemaError
from punchcard.fields import Field
from punchcard.fixed import FixedSchema
from punchcard.io import (
    NEWLINES,
    Dest,
    OnError,
    RecordReader,
    Source,
    check_on_error,
    iter_lines,
    open_dest,
    strip_terminator,
)
from punchcard.layouts import Delimited, Fixed
from punchcard.record import Record, schema_of
from punchcard.schema import FieldProblem, Schema, is_int

type OnUnknown = Literal["error", "skip", "raw"]

_ON_UNKNOWN: Final = ("error", "skip", "raw")
_SYNTAX: Final = ("sep", "quotechar", "escapechar", "quoting")


@dataclasses.dataclass(frozen=True, slots=True)
class RawLine:
    """A line of an unknown record type, from ``MultiRecord(on_unknown="raw")``.

    `MultiRecord.write` writes it back unchanged, so unknown lines can pass through.
    """

    line_no: int
    """Where it was read: the first physical line of the record."""
    text: str
    """The record's text, without the final line ending."""


class MultiRecord[T: Record]:
    """Reads and writes a file whose lines are of several record types.

    The discriminator says where each line's type code is: for Fixed types a
    ``Field(start, end)``, for Delimited types a 1-based column number. The code is
    stripped and looked up in `types`, and that class parses the whole line::

        ach = MultiRecord(
            discriminator=Field(1, 1),
            types={"1": FileHeader, "6": Detail, "9": FileControl},
        )
        for rec in ach.read("payments.ach"):
            match rec:
                case Detail(amount=amount):
                    total += amount

    `on_unknown` says what a line with a code not in `types` does: "error" (a
    `ParseError`), "skip" (dropped silently) or "raw" (yielded as a `RawLine`).

    All types share one layout kind. Fixed types may differ in length only if each
    declares its ``length``. Delimited types can't have a header and must split lines
    the same way (same ``sep``, ``quotechar``, ``escapechar`` and ``quoting``).
    Problems raise `SchemaError` here, when the `MultiRecord` is created.

    Parameterize it to name the types for a type checker, e.g.
    ``MultiRecord[FileHeader | Detail](...)``; otherwise records are typed as their
    common base class.
    """

    def __init__(
        self,
        discriminator: Field | int,
        types: Mapping[str, type[T]],
        on_unknown: OnUnknown = "error",
    ) -> None:
        self.discriminator = discriminator
        self.types = dict(types) if isinstance(types, Mapping) else types
        self.on_unknown = on_unknown
        self._schemas = self._check_types()
        self._classes = frozenset(self.types.values())
        if on_unknown not in _ON_UNKNOWN:
            raise SchemaError(
                f"MultiRecord on_unknown must be 'error', 'skip' or 'raw', got {on_unknown!r}"
            )
        first = next(iter(self._schemas.values()))
        if isinstance(first, FixedSchema):
            self._span = self._check_fixed()
        else:
            self._column = self._check_delimited()
        self._check_constants()

    # -- checks ----------------------------------------------------------------------

    def _check_types(self) -> dict[str, Schema[T]]:
        if not isinstance(self.types, Mapping) or not self.types:
            raise SchemaError(
                "MultiRecord types must be a non-empty mapping of type codes to record "
                f"classes, got {self.types!r}"
            )
        schemas: dict[str, Schema[T]] = {}
        for code, cls in self.types.items():
            if not isinstance(code, str) or not code or code != code.strip():
                raise SchemaError(
                    "MultiRecord type codes must be non-empty strings without surrounding "
                    f"spaces (the code read from a line is stripped), got {code!r}"
                )
            try:
                schemas[code] = schema_of(cls)
            except TypeError:
                raise SchemaError(
                    f"MultiRecord type {code!r} must be a Record subclass, got {cls!r}"
                ) from None
        kinds = {type(s.layout) for s in schemas.values()}
        if len(kinds) > 1:
            raise SchemaError(
                "MultiRecord types must all be Fixed or all be Delimited, got "
                + ", ".join(
                    f"{s.record_type.__name__} ({type(s.layout).__name__})"
                    for s in schemas.values()
                )
            )
        return schemas

    def _check_fixed(self) -> tuple[int, int]:
        d = self.discriminator
        if not isinstance(d, Field) or d != Field(d.start, d.end) or d.start is None:
            raise SchemaError(
                "MultiRecord of Fixed types needs discriminator=Field(start, end) with no "
                f"other options, got {d!r}"
            )
        start, end = d.start, d.end
        if not is_int(start) or not is_int(end) or not 1 <= start <= end:
            raise SchemaError(
                "MultiRecord discriminator needs 1 <= start <= end (1-based, inclusive), "
                f"got start={start!r}, end={end!r}"
            )
        lengths = {s.length for s in self._schemas.values()}
        undeclared = [
            s.record_type.__name__
            for s in self._schemas.values()
            if isinstance(s.layout, Fixed) and s.layout.length is None
        ]
        if len(lengths) > 1 and undeclared:
            raise SchemaError(
                "MultiRecord Fixed types of different lengths must each declare "
                f"Fixed(length=...); {', '.join(undeclared)} doesn't"
            )
        for s in self._schemas.values():
            assert s.length is not None  # Fixed
            if end > s.length:
                raise SchemaError(
                    f"MultiRecord discriminator ends at column {end}, past the length "
                    f"{s.length} of {s.record_type.__name__}"
                )
        return start, end

    def _check_delimited(self) -> int:
        column = self.discriminator
        if not is_int(column) or column < 1:
            raise SchemaError(
                "MultiRecord of Delimited types needs a 1-based column number as "
                f"discriminator, got {column!r}"
            )
        layouts = {s.record_type.__name__: s.layout for s in self._schemas.values()}
        for name, layout in layouts.items():
            assert isinstance(layout, Delimited)
            if layout.header:
                raise SchemaError(
                    f"MultiRecord types can't have a header (a mixed file has no single "
                    f"header row), but {name} has Delimited(header=True)"
                )
        for option in _SYNTAX:
            values = {name: getattr(layout, option) for name, layout in layouts.items()}
            if len(set(values.values())) > 1:
                shown = ", ".join(f"{name} {value!r}" for name, value in values.items())
                raise SchemaError(
                    f"MultiRecord Delimited types must split lines the same way, but "
                    f"their {option} differs: {shown}"
                )
        for s in self._schemas.values():
            assert isinstance(s, DelimitedSchema)
            if column > len(s.fields):
                raise SchemaError(
                    f"MultiRecord discriminator is column {column}, but "
                    f"{s.record_type.__name__} has only {len(s.fields)} columns"
                )
        return column

    def _check_constants(self) -> None:
        """A const field exactly at the discriminator must write its type's own code.

        Otherwise this `MultiRecord` writes lines it reads back as another type, or
        can't read back at all.
        """
        for code, schema in self._schemas.items():
            found = self._constant_code(schema)
            if found is None:
                continue
            name, where, written = found
            if written != code:
                raise SchemaError(
                    f"MultiRecord type {code!r} is {schema.record_type.__name__}, but its "
                    f"constant field {name!r} at the discriminator ({where}) writes "
                    f"{written!r}; the code and the constant must agree"
                )

    def _constant_code(self, schema: Schema[T]) -> tuple[str, str, str] | None:
        """``(field name, where, stripped text)`` of a const field at the discriminator."""
        try:
            if isinstance(schema, FixedSchema):
                start, end = self._span
                for f in schema.fields:
                    if f.options.const and (f.start, f.end) == (start, end):
                        written = schema.format_field(f, f.default())
                        return f.name, f"cols {start}-{end}", written.strip()
            else:
                assert isinstance(schema, DelimitedSchema)
                for col in schema.fields:
                    if col.options.const and col.position == self._column - 1:
                        text = col.to_text(col.default()) or ""
                        return col.name, f"column {self._column}", text.strip()
        except (FormatError, FieldProblem) as error:
            raise SchemaError(
                f"MultiRecord can't write the constant at the discriminator of "
                f"{schema.record_type.__name__}: {error}"
            ) from error
        return None

    # -- reading ---------------------------------------------------------------------

    def read(
        self,
        source: Source,
        *,
        encoding: str = "utf-8-sig",
        errors: OnError = "raise",
        skip_blank: bool = True,
    ) -> RecordReader[T | RawLine]:
        """Lazily read records of every type, as `Record.read` does for one type.

        Each line is parsed by the class its type code selects. `errors` works as for
        `Record.read`; a line with an unknown code counts as a bad line only with
        ``on_unknown="error"``.
        """
        check_on_error(errors)
        if isinstance(self.discriminator, Field):
            items = self._read_fixed(source, encoding, skip_blank)
        else:
            items = self._read_delimited(source, encoding, skip_blank)
        return RecordReader(items, errors)

    def _read_fixed(
        self, source: Source, encoding: str, skip_blank: bool
    ) -> Generator[T | RawLine | ParseError]:
        start, end = self._span
        with closing(iter_lines(source, encoding)) as lines:
            for line_no, line in lines:
                text = strip_terminator(line)
                if skip_blank and not text:
                    continue
                code = text[start - 1 : end].strip()
                schema = self._schemas.get(code)
                item: T | RawLine | ParseError | None
                if schema is None:
                    item = self._unknown(code, f"cols {start}-{end}", text, line_no)
                else:
                    try:
                        item = schema.parse(line, line_no=line_no)
                    except ParseError as error:
                        item = error
                if item is not None:
                    yield item

    def _read_delimited(
        self, source: Source, encoding: str, skip_blank: bool
    ) -> Generator[T | RawLine | ParseError]:
        first = next(iter(self._schemas.values()))
        assert isinstance(first, DelimitedSchema)
        rows = iter_rows(
            source, encoding, first.read_dialect, skip_blank=skip_blank, strip_bom=False
        )
        with closing(rows):
            for row in rows:
                cells = row.cells
                if not isinstance(cells, list):
                    yield ParseError(f"malformed line: {cells}", line_no=row.line_no, raw=row.raw)
                    continue
                cells = cells or [""]
                if len(cells) < self._column:
                    yield ParseError(
                        f"expected the record type in column {self._column}, but the line "
                        f"has {len(cells)} {'column' if len(cells) == 1 else 'columns'}",
                        line_no=row.line_no,
                        raw=row.raw,
                    )
                    continue
                code = cells[self._column - 1].strip()
                schema = self._schemas.get(code)
                if schema is None:
                    item = self._unknown(code, f"column {self._column}", row.raw, row.line_no)
                    if item is not None:
                        yield item
                    continue
                assert isinstance(schema, DelimitedSchema)
                yield schema.parse_row(row)

    def _unknown(
        self, code: str, where: str, text: str, line_no: int
    ) -> RawLine | ParseError | None:
        if self.on_unknown == "raw":
            return RawLine(line_no, text)
        if self.on_unknown == "skip":
            return None
        known = ", ".join(repr(c) for c in self.types)
        return ParseError(
            f"unknown record type {code!r} in {where}; expected one of {known}",
            line_no=line_no,
            raw=text,
        )

    # -- writing ---------------------------------------------------------------------

    def write(
        self,
        dest: Dest,
        records: Iterable[T | RawLine],
        *,
        encoding: str = "utf-8",
        newline: str = "\n",
    ) -> int:
        """Write records of any of the types, each formatted by its own class.

        A `RawLine` is written as its text, unchanged. Returns the number of lines
        written. Otherwise as `Record.write`; an object of any other type is a
        `FormatError`.
        """
        if newline not in NEWLINES:
            raise ValueError(f"newline must be one of {NEWLINES!r}, got {newline!r}")
        count = 0
        with open_dest(dest, encoding) as out:
            for count, obj in enumerate(records, start=1):
                out.write(self._format(obj, count) + newline)
        return count

    def _format(self, obj: object, line_no: int) -> str:
        if isinstance(obj, RawLine):
            return obj.text
        cls = type(obj)
        if cls not in self._classes:
            names = ", ".join(sorted({c.__name__ for c in self._classes}))
            raise FormatError(
                f"{cls.__name__} is not one of this MultiRecord's types ({names})",
                line_no=line_no,
                record_type=cls,
            )
        return schema_of(cls).format(obj, line_no=line_no)
