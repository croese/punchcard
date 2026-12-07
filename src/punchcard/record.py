"""The `Record` base class and `schema_of`."""

import dataclasses
from collections.abc import Iterable
from typing import Any, Final, Self, dataclass_transform

from punchcard.delimited import compile_delimited
from punchcard.errors import SchemaError
from punchcard.fixed import compile_fixed
from punchcard.io import NEWLINES, Dest, OnError, RecordReader, Source, check_on_error, open_dest
from punchcard.layouts import Delimited, Fixed, Layout
from punchcard.schema import Schema, field_specs

_SCHEMA_ATTR: Final = "__punchcard_schema__"


def compile_schema[T](cls: type[T], layout: Layout) -> Schema[T]:
    """Validate a dataclass against `layout` and compile it. Raises `SchemaError`."""
    specs = field_specs(cls, _reserved_names())
    if isinstance(layout, Fixed):
        return compile_fixed(cls, layout, specs)
    return compile_delimited(cls, layout, specs)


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

        class Customer(Record, layout=Delimited(sep="|", header=True)):
            id: int
            email: Annotated[str | None, Field(column="E-Mail")] = None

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
        if not isinstance(layout, (Fixed, Delimited)):
            raise SchemaError(
                f"{name}: layout must be a layout instance such as Fixed(...) or "
                f"Delimited(...), got {layout!r}"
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
        errors: OnError = "raise",
        skip_blank: bool = True,
    ) -> RecordReader[Self]:
        """Lazily read records from a path, open text file, or iterable of lines.

        Empty lines (nothing but a line ending) are skipped unless `skip_blank` is
        false. A line of spaces is a record, e.g. one whose fields are all ``None``.
        Line numbers in errors count every physical line, skipped ones included.
        A delimited record whose quoted value spans several lines is reported at its
        first line. With ``Delimited(header=True)`` the first row is the header.

        The default encoding, ``utf-8-sig``, ignores a leading byte-order mark and reads
        plain UTF-8 identically. It applies only when `source` is a path; an open file
        is read with whatever encoding it was opened with.

        The result is always a context manager. Closing it closes the file only when
        `source` is a path; a file or iterable you passed in is never closed.

        `errors` says what a bad line does: ``"raise"`` (stop with its `ParseError`),
        ``"skip"`` (drop it; its error goes on the reader's ``errors`` list), or
        ``"collect"`` (as skip, keep every record on the reader's ``records`` list, and
        raise one `ErrorGroup` at the end). See `RecordReader`.
        """
        check_on_error(errors)
        return RecordReader(schema_of(cls).read(source, encoding, skip_blank), errors)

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

        With ``Delimited(header=True)`` a header row comes first, even with no records;
        it is not counted.

        Every line, the last included, ends with `newline`. A path is opened, written
        and closed; an open file is left open. A `FormatError` stops the write, leaving
        the lines before it in the destination.
        """
        if newline not in NEWLINES:
            raise ValueError(f"newline must be one of {NEWLINES!r}, got {newline!r}")
        schema = schema_of(cls)
        with open_dest(dest, encoding) as out:
            return schema.write(out, records, newline)


def _reserved_names() -> frozenset[str]:
    """Public attributes of `Record`: a field with one of these names would hide it."""
    return frozenset(n for n in vars(Record) if not n.startswith("_"))
