"""Fixed-width records: fields at explicit 1-based, inclusive columns."""

import dataclasses
from collections.abc import Generator
from contextlib import closing
from typing import Any, override

from punchcard.errors import FormatError, ParseError, SchemaError
from punchcard.fields import Align
from punchcard.io import Source, iter_lines, strip_terminator
from punchcard.layouts import Fixed
from punchcard.schema import USE_DEFAULT, CompiledField, FieldProblem, FieldSpec, Schema, is_int


@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class FixedField(CompiledField):
    start: int
    end: int
    align: Align
    pad: str

    @property
    def width(self) -> int:
        return self.end - self.start + 1

    @property
    def _pad_is_digit_on_number(self) -> bool:
        return self.converter.numeric and self.pad.isdigit()

    def strip(self, raw: str) -> str:
        if not self.options.strip:
            return raw
        if self._pad_is_digit_on_number:
            # A zero-padded number keeps its zeros ("0000" is 0, not blank); the number
            # parser ignores leading zeros. Surrounding blanks still mean "no value".
            return raw.strip(" ")
        return raw.rstrip(self.pad) if self.align == "left" else raw.lstrip(self.pad)

    def blank(self) -> str:
        """What ``None`` is written as: all spaces, whatever the pad (§6).

        All-pad would be ambiguous: an all-zero ``pad="0"`` number reads back as 0.
        """
        return " " * self.width

    def fit(self, text: str) -> str:
        if self.align == "left":
            return text.ljust(self.width, self.pad)
        if self._pad_is_digit_on_number and text[:1] in ("+", "-"):
            # Zero padding goes between a leading sign and the digits: "-0001234",
            # not "000-1234", which would not read back as a number.
            return text[0] + text[1:].rjust(self.width - 1, self.pad)
        return text.rjust(self.width, self.pad)


class FixedSchema[T](Schema[T]):
    layout: Fixed

    def __init__(self, record_type: type[T], layout: Fixed, fields: list[FixedField]) -> None:
        super().__init__(record_type, layout)
        self.fields = tuple(fields)
        self._length = layout.length if layout.length is not None else max(f.end for f in fields)

    @property
    @override
    def length(self) -> int:
        return self._length

    @override
    def gaps(self) -> list[tuple[int, int]]:
        gaps: list[tuple[int, int]] = []
        next_free = 1
        for f in sorted(self.fields, key=lambda f: f.start):
            if f.start > next_free:
                gaps.append((next_free, f.start - 1))
            next_free = max(next_free, f.end + 1)
        if next_free <= self.length:
            gaps.append((next_free, self.length))
        return gaps

    # -- reading ---------------------------------------------------------------------

    @override
    def read(self, source: Source, encoding: str, skip_blank: bool) -> Generator[T | ParseError]:
        with closing(iter_lines(source, encoding)) as lines:
            for line_no, line in lines:
                if skip_blank and not strip_terminator(line):  # a line of spaces is a record
                    continue
                item: T | ParseError
                try:
                    item = self.parse(line, line_no=line_no)
                except ParseError as error:
                    item = error
                yield item

    @override
    def parse(self, line: str, *, line_no: int | None = None) -> T:
        line = strip_terminator(line)
        if len(line) != self.length and (
            (len(line) < self.length and self.layout.on_short == "error")
            or (len(line) > self.length and self.layout.on_long == "error")
        ):
            raise ParseError(
                f"line is {len(line)} characters, expected {self.length}",
                line_no=line_no,
                raw=line,
                record_type=self.record_type,
            )
        line = line.ljust(self.length)

        kwargs: dict[str, Any] = {}
        for f in self.fields:
            raw = line[f.start - 1 : f.end]
            try:
                value = f.to_value(f.strip(raw), raw, is_none=not raw.strip(" "))
            except FieldProblem as problem:
                raise self._error(ParseError, problem.reason, f, raw, line_no) from (
                    problem.__cause__
                )
            if value is not USE_DEFAULT:
                kwargs[f.name] = value
        return self.build(kwargs, line, line_no)

    # -- writing ---------------------------------------------------------------------

    @override
    def format(self, obj: object, *, line_no: int | None = None) -> str:
        self.check_instance(obj, line_no)
        chars = list(self.layout.fill * self.length)
        for f in self.fields:
            chars[f.start - 1 : f.end] = self.format_field(f, getattr(obj, f.name), line_no)
        return "".join(chars)

    def format_field(self, f: FixedField, value: Any, line_no: int | None = None) -> str:
        """The field's text as `format` writes it, padded to its width."""
        try:
            text = f.to_text(value)
        except FieldProblem as problem:
            raise self._error(FormatError, problem.reason, f, None, line_no) from (
                problem.__cause__
            )
        if text is None:
            return f.blank()
        if "\n" in text or "\r" in text:
            raise self._error(FormatError, f"{text!r} contains a line break", f, text, line_no)
        if len(text) > f.width:
            raise self._error(
                FormatError,
                f"{text!r} is {len(text)} characters, field width is {f.width}",
                f,
                text,
                line_no,
            )
        return f.fit(text)

    def _error[E: (ParseError, FormatError)](
        self, kind: type[E], reason: str, f: FixedField, raw: str | None, line_no: int | None
    ) -> E:
        return kind(
            reason,
            line_no=line_no,
            field=f.name,
            columns=(f.start, f.end),
            raw=raw,
            record_type=self.record_type,
        )


# -- compiling ---------------------------------------------------------------------------


def compile_fixed[T](cls: type[T], layout: Fixed, specs: list[FieldSpec]) -> FixedSchema[T]:
    fields = [_compile_field(cls.__name__, spec) for spec in specs]

    # Overlaps: walk in column order, remembering the field that reaches furthest right.
    ordered = sorted(fields, key=lambda f: (f.start, f.end))
    furthest = ordered[0]
    for f in ordered[1:]:
        if f.start <= furthest.end:
            raise SchemaError(
                f"{cls.__name__}: fields {furthest.name!r} ({furthest.start}-{furthest.end}) "
                f"and {f.name!r} ({f.start}-{f.end}) overlap"
            )
        if f.end > furthest.end:
            furthest = f

    if layout.length is not None:
        for f in fields:
            if f.end > layout.length:
                raise SchemaError(
                    f"{cls.__name__}.{f.name}: ends at column {f.end}, "
                    f"past the record length {layout.length}"
                )

    return FixedSchema(cls, layout, fields)


def _compile_field(cls_name: str, spec: FieldSpec) -> FixedField:
    def fail(message: str) -> SchemaError:
        return SchemaError(f"{cls_name}.{spec.name}: {message}")

    options, numeric = spec.options, spec.converter().numeric
    if options.column is not None:
        raise fail("column only applies to Delimited records; Fixed fields use Field(start, end)")

    start, end = options.start, options.end
    if start is None or end is None:
        raise fail("fixed-width fields need start and end columns: Annotated[T, Field(start, end)]")
    if not is_int(start) or not is_int(end):
        raise fail(f"start and end must be integers, got {start!r} and {end!r}")
    if start < 1:
        raise fail(f"start must be 1 or more (columns are 1-based), got {start}")
    if end < start:
        raise fail(f"end ({end}) is before start ({start})")

    align: Align = options.align or ("right" if numeric else "left")
    if align not in ("left", "right"):
        raise fail(f"align must be 'left' or 'right', got {align!r}")
    pad = options.pad if options.pad is not None else " "
    if not isinstance(pad, str) or len(pad) != 1:
        raise fail(f"pad must be exactly one character, got {pad!r}")
    if spec.tp is str and pad != " " and options.strip:
        raise fail(
            f"a str field with pad {pad!r} must set strip=False; stripping would also "
            f"delete {pad!r} characters that belong to the text"
        )
    if numeric and pad.isdigit() and align == "left":
        raise fail(
            f"a left-aligned number cannot be padded with {pad!r}; it would change the value"
        )

    return FixedField(**spec.common(), start=start, end=end, align=align, pad=pad)
