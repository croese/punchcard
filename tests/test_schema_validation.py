"""Every §8 rule (Fixed, plus the cross-layout ones) raises SchemaError with a clear message."""

import re
from dataclasses import dataclass, field, fields, is_dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Optional

import pytest

from punchcard import Field, Fixed, Record, SchemaError, record, schema_of


def check(message: str) -> Any:
    """`pytest.raises(SchemaError)` matching `message` literally."""
    return pytest.raises(SchemaError, match=re.escape(message))


# -- positions -------------------------------------------------------------------------


def test_field_without_field_annotation() -> None:
    with check("Bad.name: fixed-width fields need start and end columns"):

        @record(Fixed())
        @dataclass
        class Bad:
            name: str


@pytest.mark.parametrize("options", [Field(), Field(5), Field(end=5)])
def test_missing_start_or_end(options: Field) -> None:
    with check("Bad.name: fixed-width fields need start and end columns"):

        @record(Fixed())
        @dataclass
        class Bad:
            name: Annotated[str, options]


def test_start_below_one() -> None:
    with check("Bad.name: start must be 1 or more (columns are 1-based), got 0"):

        @record(Fixed())
        @dataclass
        class Bad:
            name: Annotated[str, Field(0, 4)]


def test_end_before_start() -> None:
    with check("Bad.name: end (3) is before start (4)"):

        @record(Fixed())
        @dataclass
        class Bad:
            name: Annotated[str, Field(4, 3)]


def test_positions_must_be_integers() -> None:
    # Not 1.0: Field(1.0, 4) == Field(1, 4), and typing caches Annotated[...] by equality.
    bad: Any = "1"
    with check("Bad.name: start and end must be integers, got '1' and 4"):

        @record(Fixed())
        @dataclass
        class Bad:
            name: Annotated[str, Field(bad, 4)]


def test_overlap() -> None:
    with check("Bad: fields 'a' (1-5) and 'b' (5-8) overlap"):

        @record(Fixed())
        @dataclass
        class Bad:
            a: Annotated[str, Field(1, 5)]
            b: Annotated[str, Field(5, 8)]


def test_overlap_with_a_field_contained_in_an_earlier_one() -> None:
    # 'b' does not overlap its neighbour 'c', but 'c' sits inside 'a'.
    with check("Bad: fields 'a' (1-10) and 'c' (6-7) overlap"):

        @record(Fixed())
        @dataclass
        class Bad:
            a: Annotated[str, Field(1, 10)]
            c: Annotated[str, Field(6, 7)]
            b: Annotated[str, Field(11, 12)]


def test_overlap_is_found_regardless_of_declaration_order() -> None:
    with check("Bad: fields 'a' (1-4) and 'b' (3-6) overlap"):

        @record(Fixed())
        @dataclass
        class Bad:
            b: Annotated[str, Field(3, 6)]
            a: Annotated[str, Field(1, 4)]


def test_field_past_record_length() -> None:
    with check("Bad.b: ends at column 11, past the record length 10"):

        @record(Fixed(length=10))
        @dataclass
        class Bad:
            a: Annotated[str, Field(1, 5)]
            b: Annotated[str, Field(6, 11)]


@pytest.mark.parametrize("pad", ["", "ab"])
def test_pad_must_be_one_character(pad: str) -> None:
    with check(f"Bad.name: pad must be exactly one character, got {pad!r}"):

        @record(Fixed())
        @dataclass
        class Bad:
            name: Annotated[str, Field(1, 4, pad=pad)]


@pytest.mark.parametrize("fill", ["", "ab"])
def test_fill_must_be_one_character(fill: str) -> None:
    with check(f"Fixed fill must be exactly one character, got {fill!r}"):
        Fixed(fill=fill)


# -- layout options --------------------------------------------------------------------


@pytest.mark.parametrize("length", [0, -1, True, 1.5])
def test_length_must_be_positive_integer(length: Any) -> None:
    with check(f"Fixed length must be a positive integer, got {length!r}"):
        Fixed(length=length)


def test_on_short_and_on_long_values() -> None:
    bad: Any = "truncate"
    with check("Fixed on_short must be 'error' or 'pad', got 'truncate'"):
        Fixed(on_short=bad)
    with check("Fixed on_long must be 'error' or 'ignore', got 'truncate'"):
        Fixed(on_long=bad)


def test_align_value() -> None:
    bad: Any = "center"
    with check("Bad.name: align must be 'left' or 'right', got 'center'"):

        @record(Fixed())
        @dataclass
        class Bad:
            name: Annotated[str, Field(1, 4, align=bad)]


def test_left_aligned_number_cannot_be_zero_padded() -> None:
    with check("Bad.n: a left-aligned number cannot be padded with '0'"):

        @record(Fixed())
        @dataclass
        class Bad:
            n: Annotated[int, Field(1, 4, align="left", pad="0")]


# -- types and options -----------------------------------------------------------------


def test_const_without_default() -> None:
    with check("Bad.kind: const=True needs a default value to compare against"):

        @record(Fixed())
        @dataclass
        class Bad:
            kind: Annotated[str, Field(1, 1, const=True)]


def test_implied_decimals_on_int() -> None:
    with check("Bad.n: implied_decimals is not allowed on int; use Decimal"):

        @record(Fixed())
        @dataclass
        class Bad:
            n: Annotated[int, Field(1, 4, implied_decimals=2)]


def test_implied_decimals_on_float() -> None:
    with check(
        "Bad.x: implied_decimals is not allowed on float: most decimal fractions have no "
        "exact float value, so scaling would round; use Decimal"
    ):

        @record(Fixed())
        @dataclass
        class Bad:
            x: Annotated[float, Field(1, 4, implied_decimals=2)]


@pytest.mark.parametrize(("tp", "name"), [(str, "str"), (date, "date")])
def test_implied_decimals_on_non_numeric(tp: type, name: str) -> None:
    with check(f"Bad.x: implied_decimals only applies to Decimal fields, not {name}"):

        @record(Fixed())
        @dataclass
        class Bad:
            x: Annotated[tp, Field(1, 10, implied_decimals=2)]  # type: ignore[valid-type]


def test_negative_implied_decimals() -> None:
    with check("Bad.x: implied_decimals must be a non-negative integer, got -1"):

        @record(Fixed())
        @dataclass
        class Bad:
            x: Annotated[Decimal, Field(1, 10, implied_decimals=-1)]


@pytest.mark.parametrize(("tp", "name"), [(str, "str"), (int, "int"), (Decimal, "Decimal")])
def test_fmt_on_non_temporal(tp: type, name: str) -> None:
    with check(f"Bad.x: fmt only applies to date fields, not {name}"):

        @record(Fixed())
        @dataclass
        class Bad:
            x: Annotated[tp, Field(1, 10, fmt="%Y")]  # type: ignore[valid-type]


@pytest.mark.parametrize(
    ("tp", "shown"),
    [
        (float, "float"),
        (bool, "bool"),
        (datetime, "datetime"),
        (list[int], "list[int]"),
        (str | int, "str | int"),
        (Optional[str | int], "str | int | None"),  # noqa: UP045
    ],
)
def test_unsupported_type(tp: Any, shown: str) -> None:
    with check(f"Bad.x: unsupported type {shown}; supported types are str, int, Decimal, date"):

        @record(Fixed())
        @dataclass
        class Bad:
            x: Annotated[tp, Field(1, 10)]


def test_null_values_must_be_a_tuple_of_strings() -> None:
    bad: Any = "N/A"
    with check("Bad.x: null_values must be a tuple of strings, got 'N/A'"):

        @record(Fixed())
        @dataclass
        class Bad:
            x: Annotated[str | None, Field(1, 10, null_values=bad)]


def test_two_field_annotations() -> None:
    with check("Bad.x: more than one Field(...) in the annotation"):

        @record(Fixed())
        @dataclass
        class Bad:
            x: Annotated[str, Field(1, 2), Field(1, 2)]


def test_unresolvable_annotation() -> None:
    with check("Bad: cannot resolve a type annotation"):

        @record(Fixed())
        @dataclass
        class Bad:
            x: "Annotated[Missing, Field(1, 2)]"  # type: ignore[name-defined]  # noqa: F821


# -- class-level -----------------------------------------------------------------------


@pytest.mark.parametrize("name", ["parse", "format", "read", "write"])
def test_field_named_like_a_record_method(name: str) -> None:
    with check(f"Bad.{name}: a field cannot be named {name!r}; @record adds a {name}() method"):
        record(Fixed())(type("Bad", (), {"__annotations__": {name: Annotated[str, Field(1, 2)]}}))


def test_class_that_defines_a_record_method() -> None:
    with check("Bad defines 'parse', which @record adds"):

        @record(Fixed())
        @dataclass
        class Bad:
            x: Annotated[str, Field(1, 2)]

            @classmethod
            def parse(cls) -> None: ...


def test_record_subclass_may_override_a_record_method() -> None:
    @record(Fixed())
    @dataclass
    class Fine(Record):
        x: Annotated[str, Field(1, 2)]

        @classmethod
        def parse(cls, line: str, *, line_no: int | None = None) -> "Fine":
            return super().parse(line.upper(), line_no=line_no)

    assert Fine.parse("ab").x == "AB"


def test_init_false_field_with_field_annotation() -> None:
    with check("Bad.y: a field with init=False cannot have a Field(...)"):

        @record(Fixed())
        @dataclass
        class Bad:
            x: Annotated[str, Field(1, 2)]
            y: Annotated[str, Field(3, 4)] = field(default="", init=False)


def test_no_fields() -> None:
    with check("Bad: a record needs at least one field"):

        @record(Fixed())
        @dataclass
        class Bad:
            pass


def test_record_without_a_layout() -> None:
    with check("record() takes a layout such as Fixed(...), got <class"):

        @record  # type: ignore[arg-type]
        @dataclass
        class Bad:
            x: Annotated[str, Field(1, 2)]


def test_record_on_a_non_class() -> None:
    with check("@record(...) decorates a class, got <function"):
        record(Fixed())(lambda: None)  # type: ignore[arg-type]


# -- things that are allowed -----------------------------------------------------------


def test_record_applies_dataclass_when_missing() -> None:
    @record(Fixed())
    class Plain(Record):
        x: Annotated[str, Field(1, 2)]
        y: Annotated[int, Field(3, 4)] = 0

    assert is_dataclass(Plain)
    assert [f.name for f in fields(Plain)] == ["x", "y"]
    assert Plain.parse("ab12") == Plain(x="ab", y=12)


def test_record_respects_dataclass_options() -> None:
    @record(Fixed())
    @dataclass(frozen=True, slots=True, kw_only=True)
    class Frozen(Record):
        x: Annotated[str, Field(1, 2)]

    rec = Frozen.parse("ab")
    assert rec == Frozen(x="ab")
    assert not hasattr(rec, "__dict__")
    with pytest.raises(AttributeError):
        rec.x = "cd"  # type: ignore[misc]


def test_optional_spellings_and_type_aliases() -> None:
    type Cents = Annotated[Decimal, Field(5, 8, implied_decimals=2, pad="0")]

    @record(Fixed())
    @dataclass
    class Spellings(Record):
        a: Optional[Annotated[str, Field(1, 2)]]  # noqa: UP045
        b: Annotated[str, Field(3, 4)] | None
        c: Cents | None

    assert Spellings.parse("    0123") == Spellings(None, None, Decimal("1.23"))


def test_gaps() -> None:
    @record(Fixed(length=20))
    @dataclass
    class Gappy(Record):
        b: Annotated[str, Field(6, 8)]
        a: Annotated[str, Field(3, 4)]
        c: Annotated[str, Field(9, 12)]

    assert schema_of(Gappy).gaps() == [(1, 2), (5, 5), (13, 20)]
    assert schema_of(Gappy).length == 20


def test_no_gaps_and_derived_length() -> None:
    @record(Fixed())
    @dataclass
    class Dense(Record):
        a: Annotated[str, Field(1, 4)]
        b: Annotated[str, Field(5, 9)]

    assert schema_of(Dense).gaps() == []
    assert schema_of(Dense).length == 9


def test_schema_of_a_non_record() -> None:
    with pytest.raises(TypeError, match="is not a record class"):
        schema_of(int)


def test_undecorated_subclass_is_not_a_record() -> None:
    @record(Fixed())
    @dataclass
    class Parent(Record):
        x: Annotated[str, Field(1, 2)]

    @dataclass
    class Child(Parent):
        y: Annotated[str, Field(3, 4)] = ""

    with pytest.raises(TypeError, match="Child'> is not a record class"):
        Child.parse("abcd")
