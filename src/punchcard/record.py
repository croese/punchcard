"""The `Record` base class, the compiled `Schema`, and `schema_of`."""

import dataclasses
from collections.abc import Generator, Iterable
from dataclasses import MISSING
from decimal import Decimal
from types import NoneType, UnionType
from typing import (
    Annotated,
    Any,
    Final,
    Literal,
    Self,
    TypeAliasType,
    Union,
    dataclass_transform,
    get_args,
    get_origin,
    get_type_hints,
)

from punchcard import converters
from punchcard.converters import BuiltinConverter
from punchcard.errors import FormatError, ParseError, SchemaError
from punchcard.fields import Align, Field
from punchcard.io import (
    NEWLINES,
    Dest,
    RecordReader,
    Source,
    iter_lines,
    open_dest,
    strip_terminator,
)
from punchcard.layouts import Fixed, Layout

_SCHEMA_ATTR: Final = "__punchcard_schema__"


class _UseDefault:
    """Marker: leave the argument out so the dataclass default (or factory) applies."""


_USE_DEFAULT: Final = _UseDefault()


@dataclasses.dataclass(frozen=True, slots=True)
class _FixedField:
    name: str
    start: int
    end: int
    converter: BuiltinConverter[Any]
    optional: bool
    dc_field: dataclasses.Field[Any]
    options: Field
    align: Align
    pad: str

    @property
    def width(self) -> int:
        return self.end - self.start + 1

    @property
    def has_default(self) -> bool:
        return self.dc_field.default is not MISSING or self.dc_field.default_factory is not MISSING

    def default(self) -> Any:
        if self.dc_field.default is not MISSING:
            return self.dc_field.default
        return self.dc_field.default_factory()  # type: ignore[operator]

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
        return text.rjust(self.width, self.pad)


class Schema[T]:
    """The compiled layout of a record class. Get it with `schema_of`.

    Only `length`, `layout`, `record_type` and `gaps` are public; the rest is internal.
    """

    def __init__(self, record_type: type[T], layout: Fixed, fields: list[_FixedField]) -> None:
        self.record_type = record_type
        self.layout = layout
        self._fields = tuple(fields)
        self.length: int = (
            layout.length if layout.length is not None else max(f.end for f in fields)
        )

    def gaps(self) -> list[tuple[int, int]]:
        """Column ranges (1-based, inclusive) covered by no field, in order."""
        gaps: list[tuple[int, int]] = []
        next_free = 1
        for f in sorted(self._fields, key=lambda f: f.start):
            if f.start > next_free:
                gaps.append((next_free, f.start - 1))
            next_free = max(next_free, f.end + 1)
        if next_free <= self.length:
            gaps.append((next_free, self.length))
        return gaps

    # -- reading ---------------------------------------------------------------------

    def parse(self, line: str, *, line_no: int | None = None) -> T:
        line = strip_terminator(line)
        if len(line) < self.length:
            if self.layout.on_short == "error":
                raise self._line_error(
                    f"line is {len(line)} characters, expected {self.length}", line, line_no
                )
            line = line.ljust(self.length)
        elif len(line) > self.length and self.layout.on_long == "error":
            raise self._line_error(
                f"line is {len(line)} characters, expected {self.length}", line, line_no
            )

        kwargs: dict[str, Any] = {}
        for f in self._fields:
            value = self._parse_field(f, line[f.start - 1 : f.end], line_no)
            if value is not _USE_DEFAULT:
                kwargs[f.name] = value
        try:
            return self.record_type(**kwargs)
        except ValueError as exc:  # e.g. validation in the user's __post_init__
            raise self._line_error(
                f"{self.record_type.__name__} rejected the values: {exc}", line, line_no
            ) from exc

    def _parse_field(self, f: _FixedField, raw: str, line_no: int | None) -> Any:
        text = f.strip(raw)
        value: Any
        if f.optional and (text in f.options.null_values or not raw.strip(" ")):
            value = None  # a null value, or all spaces (how None is written)
        elif text == "" and not f.converter.blank_is_value:
            # Blank in a required field (null_values only applies to Optional fields).
            # Blank text is ordinary data, but a number or date has no value to invent.
            if f.has_default and not f.options.const:
                return _USE_DEFAULT
            if not f.options.const:
                raise self._field_error(
                    ParseError,
                    f"no value in {raw!r} and the field is required (not Optional, no default)",
                    f,
                    raw,
                    line_no,
                )
            value = None  # a blank constant is a mismatch, reported below
        else:
            try:
                value = f.converter.parse(text)
            except ValueError as exc:
                reason = f"could not parse {raw!r} as {f.converter.type_name}"
                if str(exc):
                    reason += f": {exc}"
                raise self._field_error(ParseError, reason, f, raw, line_no) from exc
        if f.options.const and value != f.default():
            raise self._field_error(
                ParseError, f"expected constant {f.default()!r}, got {raw!r}", f, raw, line_no
            )
        return value

    # -- writing ---------------------------------------------------------------------

    def format(self, obj: object, *, line_no: int | None = None) -> str:
        if not isinstance(obj, self.record_type):
            raise FormatError(
                f"expected a {self.record_type.__name__}, got {type(obj).__name__}",
                line_no=line_no,
                record_type=self.record_type,
            )
        chars = list(self.layout.fill * self.length)
        for f in self._fields:
            chars[f.start - 1 : f.end] = self._format_field(f, getattr(obj, f.name), line_no)
        return "".join(chars)

    def _format_field(self, f: _FixedField, value: Any, line_no: int | None) -> str:
        if value is None:
            if not f.optional:
                raise self._field_error(
                    FormatError, "None in a field that is not Optional", f, None, line_no
                )
            return f.blank()
        if f.options.const and value != f.default():
            raise self._field_error(
                FormatError, f"expected constant {f.default()!r}, got {value!r}", f, None, line_no
            )
        if not f.converter.accepts(value):
            raise self._field_error(
                FormatError,
                f"expected {f.converter.type_name}, got {type(value).__name__} {value!r}",
                f,
                None,
                line_no,
            )
        try:
            text = f.converter.format(value)
        except ValueError as exc:
            raise self._field_error(FormatError, str(exc), f, None, line_no) from exc
        if len(text) > f.width:
            raise self._field_error(
                FormatError,
                f"{text!r} is {len(text)} characters, field width is {f.width}",
                f,
                text,
                line_no,
            )
        return f.fit(text)

    # -- errors ----------------------------------------------------------------------

    def _line_error(self, reason: str, line: str, line_no: int | None) -> ParseError:
        return ParseError(reason, line_no=line_no, raw=line, record_type=self.record_type)

    def _field_error[E: (ParseError, FormatError)](
        self, kind: type[E], reason: str, f: _FixedField, raw: str | None, line_no: int | None
    ) -> E:
        return kind(
            reason,
            line_no=line_no,
            field=f.name,
            columns=(f.start, f.end),
            raw=raw,
            record_type=self.record_type,
        )


# -- schema compilation ----------------------------------------------------------------


def _type_name(tp: object) -> str:
    if tp is NoneType:
        return "None"
    if get_origin(tp) in (Union, UnionType):
        return " | ".join(_type_name(arg) for arg in get_args(tp))
    return tp.__name__ if type(tp) is type else repr(tp)


def _unwrap(cls_name: str, name: str, annotation: Any) -> tuple[Any, Field | None, bool]:
    """Peel aliases, ``Annotated`` and ``| None`` off an annotation.

    Returns the bare type, the `Field` options found (if any), and whether ``None``
    is allowed.
    """
    options: Field | None = None
    optional = False
    tp = annotation
    while True:
        if isinstance(tp, TypeAliasType):
            tp = tp.__value__
        elif get_origin(tp) is Annotated:
            found = [m for m in tp.__metadata__ if isinstance(m, Field)]
            if len(found) > 1 or (found and options is not None):
                raise SchemaError(f"{cls_name}.{name}: more than one Field(...) in the annotation")
            if found:
                options = found[0]
            tp = get_args(tp)[0]
        elif get_origin(tp) in (Union, UnionType) and NoneType in get_args(tp):
            rest = [a for a in get_args(tp) if a is not NoneType]
            if len(rest) != 1:
                return tp, options, optional  # a real union: reported as unsupported
            optional = True
            tp = rest[0]
        else:
            return tp, options, optional


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _compile_field(
    cls: type, layout: Fixed, dc_field: dataclasses.Field[Any], annotation: Any
) -> _FixedField:
    cls_name, name = cls.__name__, dc_field.name

    def fail(message: str) -> SchemaError:
        return SchemaError(f"{cls_name}.{name}: {message}")

    tp, options, optional = _unwrap(cls_name, name, annotation)
    if options is None:
        options = Field()

    if name in _reserved_names():
        raise fail(f"a field cannot be named {name!r}: Record defines {name}(); rename the field")

    # Positions (Fixed).
    start, end = options.start, options.end
    if start is None or end is None:
        raise fail("fixed-width fields need start and end columns: Annotated[T, Field(start, end)]")
    if not _is_int(start) or not _is_int(end):
        raise fail(f"start and end must be integers, got {start!r} and {end!r}")
    if start < 1:
        raise fail(f"start must be 1 or more (columns are 1-based), got {start}")
    if end < start:
        raise fail(f"end ({end}) is before start ({start})")

    # implied_decimals is Decimal-only. Checked before type support so that float, which
    # gets a converter in milestone 3, is already refused here.
    implied = options.implied_decimals
    if not _is_int(implied) or implied < 0:
        raise fail(f"implied_decimals must be a non-negative integer, got {implied!r}")
    if implied > 0 and tp is int:
        raise fail("implied_decimals is not allowed on int; use Decimal")
    if implied > 0 and tp is float:
        raise fail(
            "implied_decimals is not allowed on float: most decimal fractions have no exact "
            "float value, so scaling would round; use Decimal"
        )
    if implied > 0 and tp is not Decimal:
        raise fail(f"implied_decimals only applies to Decimal fields, not {_type_name(tp)}")

    # Type.
    if not converters.is_supported(tp):
        raise fail(
            f"unsupported type {_type_name(tp)}; supported types are str, int, Decimal, date"
        )
    numeric = converters.is_numeric(tp)

    # Other options.
    if options.fmt is not None and not converters.is_temporal(tp):
        raise fail(f"fmt only applies to date fields, not {_type_name(tp)}")
    if isinstance(options.null_values, str) or not all(
        isinstance(v, str) for v in options.null_values
    ):
        raise fail(f"null_values must be a tuple of strings, got {options.null_values!r}")
    has_default = dc_field.default is not MISSING or dc_field.default_factory is not MISSING
    if options.const and not has_default:
        raise fail("const=True needs a default value to compare against")

    align: Align = options.align or ("right" if numeric else "left")
    if align not in ("left", "right"):
        raise fail(f"align must be 'left' or 'right', got {align!r}")
    pad = options.pad if options.pad is not None else " "
    if not isinstance(pad, str) or len(pad) != 1:
        raise fail(f"pad must be exactly one character, got {pad!r}")
    if tp is str and pad != " " and options.strip:
        raise fail(
            f"a str field with pad {pad!r} must set strip=False; stripping would also "
            f"delete {pad!r} characters that belong to the text"
        )
    if numeric and pad.isdigit() and align == "left":
        raise fail(
            f"a left-aligned number cannot be padded with {pad!r}; it would change the value"
        )

    return _FixedField(
        name=name,
        start=start,
        end=end,
        converter=converters.resolve(tp, options),
        optional=optional,
        dc_field=dc_field,
        options=options,
        align=align,
        pad=pad,
    )


def compile_schema[T](cls: type[T], layout: Layout) -> Schema[T]:
    """Validate a dataclass against `layout` and compile it. Raises `SchemaError`."""
    try:
        hints = get_type_hints(cls, include_extras=True)
    except NameError as exc:
        raise SchemaError(f"{cls.__name__}: cannot resolve a type annotation: {exc}") from exc

    fields: list[_FixedField] = []
    for dc_field in dataclasses.fields(cls):  # type: ignore[arg-type]
        if not dc_field.init:
            _, options, _ = _unwrap(cls.__name__, dc_field.name, hints[dc_field.name])
            if options is not None:
                raise SchemaError(
                    f"{cls.__name__}.{dc_field.name}: a field with init=False cannot have a "
                    "Field(...); it is never read from a line"
                )
            continue  # not part of the layout
        fields.append(_compile_field(cls, layout, dc_field, hints[dc_field.name]))

    if not fields:
        raise SchemaError(f"{cls.__name__}: a record needs at least one field")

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

    return Schema(cls, layout, fields)


def schema_of[T](cls: type[T]) -> Schema[T]:
    """Return the compiled schema of a record class, e.g. to check its `gaps`.

    Raises `TypeError` for a class that is not a `Record` subclass.
    """
    schema = cls.__dict__.get(_SCHEMA_ATTR) if isinstance(cls, type) else None
    if not isinstance(schema, Schema):
        raise TypeError(f"{cls!r} is not a record class; subclass Record with layout=...")
    return schema


# -- public API ------------------------------------------------------------------------


# dataclasses.dataclass arguments that need a new class object. __init_subclass__ runs
# after the class exists and cannot replace it, so these cannot be honoured.
_NEEDS_NEW_CLASS: Final = ("slots", "weakref_slot")


@dataclass_transform(field_specifiers=(dataclasses.field, dataclasses.Field))
class Record:
    """Base class for records. Subclass it with a ``layout=`` class argument::

        class Detail(Record, layout=Fixed(length=94), kw_only=True):
            record_type: Annotated[str, Field(1, 1, const=True)] = "6"
            account: Annotated[str, Field(2, 17)]
            ...

    Fixed-width text round-trips exactly except at its padded edge: ``"ab "`` in a
    left-aligned field reads back as ``"ab"``, because the trailing space looks like
    padding. Use ``Field(..., strip=False)`` to keep the raw text.

    Each subclass becomes a dataclass: every class argument other than ``layout``
    (``kw_only``, ``frozen``, ``order``, ``eq``, ...) is passed to
    `dataclasses.dataclass`. Don't also apply ``@dataclass``. The schema is
    validated when the class is defined, and problems raise `SchemaError`.

    ``slots=True`` and ``weakref_slot=True`` are not supported and raise
    `SchemaError`: dataclasses implements them by creating a new class, and a
    class cannot be replaced while it is being created.

    Type checkers see the generated ``__init__`` (PEP 681), and `parse`, `format`,
    `read` and `write` are typed with the subclass: ``Detail.parse(line)`` is a
    ``Detail``. These names, and any other public attribute of `Record`, cannot be
    used as field names.

    A subclass of a record class is a record too, and needs its own ``layout=``
    (it may reuse the parent's, e.g. ``layout=schema_of(Parent).layout``).
    """

    __slots__ = ()

    def __init_subclass__(cls, *, layout: Layout | None = None, **dataclass_args: Any) -> None:
        super().__init_subclass__()
        name = cls.__name__
        if layout is None:
            raise SchemaError(
                f"{name}: a record needs a layout, e.g. class {name}(Record, layout=Fixed(...))"
            )
        if not isinstance(layout, Fixed):
            raise SchemaError(
                f"{name}: layout must be a layout instance such as Fixed(...), got {layout!r}"
            )
        for arg in _NEEDS_NEW_CLASS:
            if dataclass_args.get(arg):
                raise SchemaError(
                    f"{name}: {arg}=True is not supported; dataclasses would have to replace "
                    "the class, which Record cannot do while the class is being created"
                )
        try:
            dataclasses.dataclass(cls, **dataclass_args)
        except (TypeError, ValueError) as exc:  # bad arguments or field order, mutable default
            raise SchemaError(f"{name}: {exc}") from exc
        setattr(cls, _SCHEMA_ATTR, compile_schema(cls, layout))

    @classmethod
    def parse(cls, line: str, *, line_no: int | None = None) -> Self:
        """Parse one line (a trailing line ending is ignored) into a record."""
        return schema_of(cls).parse(line, line_no=line_no)

    @classmethod
    def format(cls, obj: Self) -> str:
        """Format one record as a line, without a line ending."""
        return schema_of(cls).format(obj)

    @classmethod
    def read(
        cls,
        source: Source,
        *,
        encoding: str = "utf-8-sig",
        errors: Literal["raise"] = "raise",
        skip_blank: bool = True,
    ) -> RecordReader[Self]:
        """Lazily read records from a path, open text file, or iterable of lines.

        Empty lines (nothing but a line ending) are skipped unless `skip_blank` is
        false. A line of spaces is a record, e.g. one whose fields are all ``None``.
        Line numbers in errors count every physical line, skipped ones included.

        The default encoding, ``utf-8-sig``, ignores a leading byte-order mark and reads
        plain UTF-8 identically. It applies only when `source` is a path; an open file
        is read with whatever encoding it was opened with.

        The result is always a context manager. Closing it closes the file only when
        `source` is a path; a file or iterable you passed in is never closed.
        """
        if errors != "raise":
            raise ValueError(f"errors={errors!r} is not supported yet; use errors='raise'")
        return RecordReader(_read(schema_of(cls), source, encoding, skip_blank))

    @classmethod
    def write(
        cls,
        dest: Dest,
        records: Iterable[Self],
        *,
        encoding: str = "utf-8",
        newline: str = "\n",
    ) -> int:
        """Write records to a path or open text file, one per line. Returns the count.

        Every line, the last included, ends with `newline`. A path is opened, written
        and closed; an open file is left open. A `FormatError` stops the write, leaving
        the lines before it in the destination.
        """
        if newline not in NEWLINES:
            raise ValueError(f"newline must be one of {NEWLINES!r}, got {newline!r}")
        schema = schema_of(cls)
        count = 0
        with open_dest(dest, encoding) as out:
            for count, obj in enumerate(records, start=1):
                out.write(schema.format(obj, line_no=count) + newline)
        return count


def _read[T](schema: Schema[T], source: Source, encoding: str, skip_blank: bool) -> Generator[T]:
    for line_no, line in iter_lines(source, encoding):
        if skip_blank and not strip_terminator(line):  # a line of spaces is a record
            continue
        yield schema.parse(line, line_no=line_no)


def _reserved_names() -> frozenset[str]:
    """Public attributes of `Record`: a field with one of these names would hide it."""
    return frozenset(n for n in vars(Record) if not n.startswith("_"))
