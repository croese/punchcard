"""The compiled `Schema` base class and what both layouts share.

`fixed.py` and `delimited.py` build on this: they locate each field's text in a line
and report errors with their own kind of location (columns, or a column index).
The rules for turning field text into a value and back, including null handling and
``const``, live here so both layouts apply them identically.
"""

import dataclasses
from abc import ABC, abstractmethod
from collections.abc import Generator, Iterable
from dataclasses import MISSING
from decimal import Decimal
from types import NoneType, UnionType
from typing import Any, Final, Union, get_args, get_origin, get_type_hints

from punchcard import converters
from punchcard.converters import BuiltinConverter
from punchcard.errors import FormatError, ParseError, SchemaError
from punchcard.fields import Field, unwrap
from punchcard.io import Source, Writable
from punchcard.layouts import Layout


class UseDefault:
    """Marker: leave the argument out so the dataclass default (or factory) applies."""


USE_DEFAULT: Final = UseDefault()


class FieldProblem(Exception):
    """Raised by `CompiledField` with a reason; the schema adds the location."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class CompiledField:
    """One field of a record, with the conversion rules both layouts share."""

    name: str
    converter: BuiltinConverter[Any]
    optional: bool
    dc_field: dataclasses.Field[Any]
    options: Field

    @property
    def has_default(self) -> bool:
        return self.dc_field.default is not MISSING or self.dc_field.default_factory is not MISSING

    def default(self) -> Any:
        if self.dc_field.default is not MISSING:
            return self.dc_field.default
        return self.dc_field.default_factory()  # type: ignore[operator]

    def to_value(self, text: str, raw: str, *, is_none: bool = False) -> Any:
        """Turn stripped field `text` into a value, or `USE_DEFAULT`.

        `raw` is the unstripped text, for messages. `is_none` lets a layout declare
        the field null for its own reasons (Fixed: the field is all spaces).
        Raises `FieldProblem`.
        """
        value: Any
        if self.optional and (is_none or text in self.options.null_values):
            value = None
        elif text == "" and not self.converter.blank_is_value:
            # Blank in a required field (null_values only applies to Optional fields).
            # Blank text is ordinary data, but a number or date has no value to invent.
            if self.has_default and not self.options.const:
                return USE_DEFAULT
            if not self.options.const:
                raise FieldProblem(
                    f"no value in {raw!r} and the field is required (not Optional, no default)"
                )
            value = None  # a blank constant is a mismatch, reported below
        else:
            try:
                value = self.converter.parse(text)
            except ValueError as exc:
                reason = f"could not parse {raw!r} as {self.converter.type_name}"
                if str(exc):
                    reason += f": {exc}"
                raise FieldProblem(reason) from exc
        if self.options.const and value != self.default():
            raise FieldProblem(f"expected constant {self.default()!r}, got {raw!r}")
        return value

    def to_text(self, value: Any) -> str | None:
        """Turn a value into field text, or ``None`` for a ``None`` value.

        The layout decides how ``None`` is written. Raises `FieldProblem`.
        """
        if value is None:
            if not self.optional:
                raise FieldProblem("None in a field that is not Optional")
            return None
        if self.options.const and value != self.default():
            raise FieldProblem(f"expected constant {self.default()!r}, got {value!r}")
        if not self.converter.accepts(value):
            raise FieldProblem(
                f"expected {self.converter.type_name}, got {type(value).__name__} {value!r}"
            )
        try:
            return self.converter.format(value)
        except ValueError as exc:
            raise FieldProblem(str(exc)) from exc


class Schema[T](ABC):
    """The compiled layout of a record class. Get it with `schema_of`.

    Public: `record_type`, `layout`, `length` and `gaps()`. The rest is internal.
    """

    record_type: type[T]
    layout: Layout

    def __init__(self, record_type: type[T], layout: Layout) -> None:
        self.record_type = record_type
        self.layout = layout

    @property
    @abstractmethod
    def length(self) -> int | None:
        """Fixed: the record length. Delimited: ``None``."""

    @abstractmethod
    def gaps(self) -> list[tuple[int, int]]:
        """Fixed: column ranges (1-based, inclusive) no field covers. Delimited: ``[]``."""

    @abstractmethod
    def parse(self, line: str, *, line_no: int | None = None) -> T: ...

    @abstractmethod
    def format(self, obj: object, *, line_no: int | None = None) -> str: ...

    @abstractmethod
    def read(self, source: Source, encoding: str, skip_blank: bool) -> Generator[T]: ...

    def write(self, out: Writable, records: Iterable[object], newline: str) -> int:
        """Write one line per record. Returns the number of records written."""
        count = 0
        for count, obj in enumerate(records, start=1):
            out.write(self.format(obj, line_no=count) + newline)
        return count

    def build(self, kwargs: dict[str, Any], raw: str, line_no: int | None) -> T:
        """Construct the record, turning a `ValueError` from ``__post_init__`` into a
        `ParseError` for the line."""
        try:
            return self.record_type(**kwargs)
        except ValueError as exc:
            raise ParseError(
                f"{self.record_type.__name__} rejected the values: {exc}",
                line_no=line_no,
                raw=raw,
                record_type=self.record_type,
            ) from exc

    def check_instance(self, obj: object, line_no: int | None) -> None:
        if not isinstance(obj, self.record_type):
            raise FormatError(
                f"expected a {self.record_type.__name__}, got {type(obj).__name__}",
                line_no=line_no,
                record_type=self.record_type,
            )


# -- compiling fields --------------------------------------------------------------------


def type_name(tp: object) -> str:
    if tp is NoneType:
        return "None"
    if get_origin(tp) in (Union, UnionType):
        return " | ".join(type_name(arg) for arg in get_args(tp))
    return tp.__name__ if type(tp) is type else repr(tp)


def is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


@dataclasses.dataclass(frozen=True, slots=True)
class FieldSpec:
    """A field's annotation, checked for everything that doesn't depend on the layout."""

    dc_field: dataclasses.Field[Any]
    tp: Any
    options: Field
    optional: bool
    explicit: bool
    """Whether the annotation had a `Field(...)`."""

    @property
    def name(self) -> str:
        return self.dc_field.name

    def converter(self) -> BuiltinConverter[Any]:
        return converters.resolve(self.tp, self.options)

    def common(self) -> dict[str, Any]:
        """Keyword arguments for `CompiledField`."""
        return {
            "name": self.name,
            "converter": self.converter(),
            "optional": self.optional,
            "dc_field": self.dc_field,
            "options": self.options,
        }


def field_specs(cls: type, reserved: frozenset[str]) -> list[FieldSpec]:
    """Check every init field of the dataclass `cls` for the layout-independent §8 rules."""
    try:
        hints = get_type_hints(cls, include_extras=True)
    except NameError as exc:
        raise SchemaError(f"{cls.__name__}: cannot resolve a type annotation: {exc}") from exc

    specs: list[FieldSpec] = []
    for dc_field in dataclasses.fields(cls):
        owner = f"{cls.__name__}.{dc_field.name}"
        tp, options, optional = unwrap(owner, hints[dc_field.name])
        if not dc_field.init:
            if options is not None:
                raise SchemaError(
                    f"{owner}: a field with init=False cannot have a Field(...); "
                    "it is never read from a line"
                )
            continue  # not part of the layout
        spec = FieldSpec(dc_field, tp, options or Field(), optional, options is not None)
        _check_common(owner, spec, reserved)
        specs.append(spec)

    if not specs:
        raise SchemaError(f"{cls.__name__}: a record needs at least one field")
    return specs


def _check_common(owner: str, spec: FieldSpec, reserved: frozenset[str]) -> None:
    def fail(message: str) -> SchemaError:
        return SchemaError(f"{owner}: {message}")

    name, tp, options = spec.name, spec.tp, spec.options
    if name in reserved:
        raise fail(f"a field cannot be named {name!r}: Record defines {name}(); rename the field")

    # implied_decimals is Decimal-only. Checked before type support so that float, which
    # gets a converter in milestone 3, is already refused here.
    implied = options.implied_decimals
    if not is_int(implied) or implied < 0:
        raise fail(f"implied_decimals must be a non-negative integer, got {implied!r}")
    if implied > 0 and tp is int:
        raise fail("implied_decimals is not allowed on int; use Decimal")
    if implied > 0 and tp is float:
        raise fail(
            "implied_decimals is not allowed on float: most decimal fractions have no exact "
            "float value, so scaling would round; use Decimal"
        )
    if implied > 0 and tp is not Decimal:
        raise fail(f"implied_decimals only applies to Decimal fields, not {type_name(tp)}")

    if not converters.is_supported(tp):
        raise fail(f"unsupported type {type_name(tp)}; supported types are str, int, Decimal, date")
    if options.fmt is not None and not converters.is_temporal(tp):
        raise fail(f"fmt only applies to date fields, not {type_name(tp)}")
    if isinstance(options.null_values, str) or not all(
        isinstance(v, str) for v in options.null_values
    ):
        raise fail(f"null_values must be a tuple of strings, got {options.null_values!r}")
    if options.const and not (
        spec.dc_field.default is not MISSING or spec.dc_field.default_factory is not MISSING
    ):
        raise fail("const=True needs a default value to compare against")
