"""Every §8 rule (Fixed, plus the cross-layout ones) raises SchemaError with a clear message."""

import enum
import io
import re
from dataclasses import field, fields, is_dataclass
from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Literal, Optional

import pytest

from punchcard import Delimited, Field, Fixed, Record, SchemaError, schema_of


def check(message: str) -> Any:
    """`pytest.raises(SchemaError)` matching `message` literally."""
    return pytest.raises(SchemaError, match=re.escape(message))


# -- positions -------------------------------------------------------------------------


def test_field_without_field_annotation() -> None:
    with check("Bad.name: fixed-width fields need start and end columns"):

        class Bad(Record, layout=Fixed()):
            name: str


@pytest.mark.parametrize("options", [Field(), Field(5), Field(end=5)])
def test_missing_start_or_end(options: Field) -> None:
    with check("Bad.name: fixed-width fields need start and end columns"):

        class Bad(Record, layout=Fixed()):
            name: Annotated[str, options]


def test_start_below_one() -> None:
    with check("Bad.name: start must be 1 or more (columns are 1-based), got 0"):

        class Bad(Record, layout=Fixed()):
            name: Annotated[str, Field(0, 4)]


def test_end_before_start() -> None:
    with check("Bad.name: end (3) is before start (4)"):

        class Bad(Record, layout=Fixed()):
            name: Annotated[str, Field(4, 3)]


def test_positions_must_be_integers() -> None:
    # Not 1.0: Field(1.0, 4) == Field(1, 4), and typing caches Annotated[...] by equality.
    bad: Any = "1"
    with check("Bad.name: start and end must be integers, got '1' and 4"):

        class Bad(Record, layout=Fixed()):
            name: Annotated[str, Field(bad, 4)]


def test_overlap() -> None:
    with check("Bad: fields 'a' (1-5) and 'b' (5-8) overlap"):

        class Bad(Record, layout=Fixed()):
            a: Annotated[str, Field(1, 5)]
            b: Annotated[str, Field(5, 8)]


def test_overlap_with_a_field_contained_in_an_earlier_one() -> None:
    # 'b' does not overlap its neighbour 'c', but 'c' sits inside 'a'.
    with check("Bad: fields 'a' (1-10) and 'c' (6-7) overlap"):

        class Bad(Record, layout=Fixed()):
            a: Annotated[str, Field(1, 10)]
            c: Annotated[str, Field(6, 7)]
            b: Annotated[str, Field(11, 12)]


def test_overlap_is_found_regardless_of_declaration_order() -> None:
    with check("Bad: fields 'a' (1-4) and 'b' (3-6) overlap"):

        class Bad(Record, layout=Fixed()):
            b: Annotated[str, Field(3, 6)]
            a: Annotated[str, Field(1, 4)]


def test_field_past_record_length() -> None:
    with check("Bad.b: ends at column 11, past the record length 10"):

        class Bad(Record, layout=Fixed(length=10)):
            a: Annotated[str, Field(1, 5)]
            b: Annotated[str, Field(6, 11)]


@pytest.mark.parametrize("pad", ["", "ab"])
def test_pad_must_be_one_character(pad: str) -> None:
    with check(f"Bad.name: pad must be exactly one character, got {pad!r}"):

        class Bad(Record, layout=Fixed()):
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

        class Bad(Record, layout=Fixed()):
            name: Annotated[str, Field(1, 4, align=bad)]


@pytest.mark.parametrize(("pad", "align"), [("0", "right"), ("*", "left"), (".", "right")])
def test_text_with_a_non_space_pad_must_set_strip_false(pad: str, align: Any) -> None:
    with check(
        f"Bad.code: a str field with pad {pad!r} must set strip=False; stripping would also "
        f"delete {pad!r} characters that belong to the text"
    ):

        class Bad(Record, layout=Fixed()):
            code: Annotated[str, Field(1, 6, align=align, pad=pad)]


def test_non_space_pad_is_allowed_with_strip_false_and_on_numbers() -> None:
    class Fine(Record, layout=Fixed()):
        code: Annotated[str, Field(1, 6, align="right", pad="0", strip=False)]
        spaced: Annotated[str, Field(7, 8, pad=" ")]
        n: Annotated[int, Field(9, 12, pad="*")]

    assert Fine.parse("000012ab**12") == Fine("000012", "ab", 12)


def test_left_aligned_number_cannot_be_zero_padded() -> None:
    with check("Bad.n: a left-aligned number cannot be padded with '0'"):

        class Bad(Record, layout=Fixed()):
            n: Annotated[int, Field(1, 4, align="left", pad="0")]


# -- types and options -----------------------------------------------------------------


def test_const_without_default() -> None:
    with check("Bad.kind: const=True needs a default value to compare against"):

        class Bad(Record, layout=Fixed()):
            kind: Annotated[str, Field(1, 1, const=True)]


def test_implied_decimals_on_int() -> None:
    with check("Bad.n: implied_decimals is not allowed on int; use Decimal"):

        class Bad(Record, layout=Fixed()):
            n: Annotated[int, Field(1, 4, implied_decimals=2)]


def test_implied_decimals_on_float() -> None:
    with check(
        "Bad.x: implied_decimals is not allowed on float: most decimal fractions have no "
        "exact float value, so scaling would round; use Decimal"
    ):

        class Bad(Record, layout=Fixed()):
            x: Annotated[float, Field(1, 4, implied_decimals=2)]


@pytest.mark.parametrize(("tp", "name"), [(str, "str"), (date, "date")])
def test_implied_decimals_on_non_numeric(tp: type, name: str) -> None:
    with check(f"Bad.x: implied_decimals only applies to Decimal fields, not {name}"):

        class Bad(Record, layout=Fixed()):
            x: Annotated[tp, Field(1, 10, implied_decimals=2)]  # type: ignore[valid-type]


def test_negative_implied_decimals() -> None:
    with check("Bad.x: implied_decimals must be a non-negative integer, got -1"):

        class Bad(Record, layout=Fixed()):
            x: Annotated[Decimal, Field(1, 10, implied_decimals=-1)]


@pytest.mark.parametrize(
    ("tp", "name"),
    [(str, "str"), (int, "int"), (Decimal, "Decimal"), (float, "float"), (bool, "bool")],
)
def test_fmt_on_non_temporal(tp: type, name: str) -> None:
    with check(f"Bad.x: fmt only applies to date, datetime and time fields, not {name}"):

        class Bad(Record, layout=Fixed()):
            x: Annotated[tp, Field(1, 10, fmt="%Y")]  # type: ignore[valid-type]


@pytest.mark.parametrize(
    ("tp", "shown"),
    [
        (list[int], "list[int]"),
        (bytes, "bytes"),
        (complex, "complex"),
        (str | int, "str | int"),
        (Optional[str | int], "str | int | None"),  # noqa: UP045
    ],
)
def test_unsupported_type(tp: Any, shown: str) -> None:
    with check(
        f"Bad.x: unsupported type {shown}; supported types are str, int, Decimal, float, "
        "bool, date, datetime, time, an Enum or a Literal, or pass Field(converter=...)"
    ):

        class Bad(Record, layout=Fixed()):
            x: Annotated[tp, Field(1, 10)]


@pytest.mark.parametrize("bad", ["N/A", ("", 0)])
def test_null_values_must_be_a_tuple_of_strings(bad: Any) -> None:
    with check(f"Bad.x: null_values must be a tuple of strings, got {bad!r}"):

        class Bad(Record, layout=Fixed()):
            x: Annotated[str | None, Field(1, 10, null_values=bad)]


def test_two_field_annotations() -> None:
    with check("Bad.x: more than one Field(...) in the annotation"):

        class Bad(Record, layout=Fixed()):
            x: Annotated[str, Field(1, 2), Field(1, 2)]


def test_unresolvable_annotation() -> None:
    with check("Bad: cannot resolve a type annotation"):

        class Bad(Record, layout=Fixed()):
            x: "Annotated[Missing, Field(1, 2)]"  # type: ignore[name-defined]  # noqa: F821


# -- Delimited -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("options", "option"),
    [
        (Field(1, 4), "start"),
        (Field(end=4), "end"),
        (Field(align="right"), "align"),
        (Field(pad="0"), "pad"),
    ],
)
def test_delimited_forbids_fixed_width_options(options: Field, option: str) -> None:
    with check(
        f"Bad.x: {option} is for Fixed records only; a Delimited field's column is its "
        "position in the class"
    ):

        class Bad(Record, layout=Delimited()):
            x: Annotated[str, options]


def test_delimited_duplicate_column_names() -> None:
    with check("Bad: fields 'a' and 'b' both use column 'a'"):

        class Bad(Record, layout=Delimited(header=True)):
            a: str
            b: Annotated[str, Field(column="a")]


def test_delimited_duplicate_column_overrides() -> None:
    with check("Bad: fields 'a' and 'b' both use column 'Name'"):

        class Bad(Record, layout=Delimited()):
            a: Annotated[str, Field(column="Name")]
            b: Annotated[str, Field(column="Name")]


@pytest.mark.parametrize("column", ["", " Name", "Name ", 5])
def test_delimited_column_must_be_a_clean_name(column: Any) -> None:
    with check(
        f"Bad.a: column must be a non-empty name without surrounding spaces, got {column!r}"
    ):

        class Bad(Record, layout=Delimited()):
            a: Annotated[str, Field(column=column)]


@pytest.mark.parametrize("char", ["|", '"', "\n", "\r"])
def test_delimited_header_name_must_be_writable(char: str) -> None:
    # Regression (§10): with quoting="none" and no escapechar this failed only at
    # write time, as "cannot write the record".
    column = f"a{char}b"
    with check(
        f"Bad.a: column {column!r} contains {char!r}, which quoting='none' can't write in "
        "the header without an escapechar"
    ):

        class Bad(Record, layout=Delimited(sep="|", quoting="none", header=True)):
            a: Annotated[str, Field(column=column)]


@pytest.mark.parametrize("char", ["|", '"', "\n", "\r"])
def test_delimited_unwritable_name_is_allowed_without_a_header(char: str) -> None:
    # The same class as above with header=False: the names are never written (§5.3).
    class Fine(Record, layout=Delimited(sep="|", quoting="none", header=False)):
        a: Annotated[str, Field(column=f"a{char}b")]

    out = io.StringIO()
    assert Fine.write(out, [Fine("x")]) == 1
    assert out.getvalue() == "x\n"
    assert list(Fine.read(["x\n"])) == [Fine("x")]


def test_delimited_header_name_writable_with_escapechar_or_quoting() -> None:
    class Escaped(Record, layout=Delimited(quoting="none", escapechar="\\", header=True)):
        a: Annotated[str, Field(column="a,b")]

    class Quoted(Record, layout=Delimited(header=True)):
        a: Annotated[str, Field(column="a,b")]

    out = io.StringIO()
    Escaped.write(out, [])
    Quoted.write(out, [])
    assert out.getvalue() == 'a\\,b\n"a,b"\n'


def test_column_on_a_fixed_record() -> None:
    with check(
        "Bad.a: column only applies to Delimited records; Fixed fields use Field(start, end)"
    ):

        class Bad(Record, layout=Fixed()):
            a: Annotated[str, Field(1, 2, column="A")]


def test_delimited_record_needs_fields() -> None:
    with check("Bad: a record needs at least one field"):

        class Bad(Record, layout=Delimited()):
            pass


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"sep": ""}, "Delimited sep must be exactly one character, got ''"),
        ({"sep": "||"}, "Delimited sep must be exactly one character, got '||'"),
        ({"sep": None}, "Delimited sep must be exactly one character, got None"),
        ({"sep": "\n"}, "Delimited sep cannot be a line break, got '\\n'"),
        ({"quotechar": "''"}, "Delimited quotechar must be exactly one character, got \"''\""),
        ({"escapechar": "\r"}, "Delimited escapechar cannot be a line break, got '\\r'"),
        ({"sep": '"'}, "Delimited sep '\"' must differ from quotechar and escapechar"),
        ({"escapechar": ","}, "Delimited sep ',' must differ from quotechar and escapechar"),
        (
            {"quotechar": "'", "escapechar": "'"},
            'Delimited quotechar and escapechar must differ, both are "\'"',
        ),
        (
            {"quoting": "some"},
            "Delimited quoting must be 'minimal', 'all', 'nonnumeric' or 'none', got 'some'",
        ),
        ({"quotechar": None}, "Delimited quotechar=None needs quoting='none', not 'minimal'"),
        ({"header": "yes"}, "Delimited header must be True or False, got 'yes'"),
        (
            {"header_match": "loose"},
            "Delimited header_match must be 'exact', 'names' or 'ignore', got 'loose'",
        ),
        (
            {"extra_columns": "keep"},
            "Delimited extra_columns must be 'error' or 'ignore', got 'keep'",
        ),
    ],
)
def test_delimited_options(kwargs: dict[str, Any], message: str) -> None:
    with check(message):
        Delimited(**kwargs)


def test_delimited_options_that_are_allowed() -> None:
    Delimited(sep="\t", quotechar="'", escapechar="\\")
    Delimited(quotechar=None, quoting="none")


# -- class-level -----------------------------------------------------------------------


@pytest.mark.parametrize("name", ["parse", "format", "read", "write"])
def test_field_named_like_a_record_method(name: str) -> None:
    namespace = {"__annotations__": {name: Annotated[str, Field(1, 2)]}}
    with check(f"Bad.{name}: a field cannot be named {name!r}: Record defines {name}()"):
        type("Bad", (Record,), namespace, layout=Fixed())


def test_record_subclass_may_override_a_record_method() -> None:
    class Fine(Record, layout=Fixed()):
        x: Annotated[str, Field(1, 2)]

        @classmethod
        def parse(cls, line: str, *, line_no: int | None = None) -> "Fine":
            return super().parse(line.upper(), line_no=line_no)

    assert Fine.parse("ab").x == "AB"


def test_init_false_field_with_field_annotation() -> None:
    with check("Bad.y: a field with init=False cannot have a Field(...)"):

        class Bad(Record, layout=Fixed()):
            x: Annotated[str, Field(1, 2)]
            y: Annotated[str, Field(3, 4)] = field(default="", init=False)


def test_init_false_field_without_field_annotation_is_not_in_the_layout() -> None:
    class Counted(Record, layout=Fixed()):
        x: Annotated[str, Field(1, 2)]
        seen: int = field(default=0, init=False)

    assert schema_of(Counted).length == 2
    assert Counted.parse("ab").seen == 0
    assert Counted.format(Counted("ab")) == "ab"


def test_no_fields() -> None:
    with check("Bad: a record needs at least one field"):

        class Bad(Record, layout=Fixed()):
            pass


def test_missing_layout() -> None:
    with check("Bad: a record needs a layout, e.g. class Bad(Record, layout=Fixed(...))"):

        class Bad(Record):
            x: Annotated[str, Field(1, 2)]


@pytest.mark.parametrize("layout", [Fixed, Delimited, 94, "Fixed(length=94)"])
def test_invalid_layout(layout: Any) -> None:
    with check(
        "Bad: layout must be a layout instance such as Fixed(...) or Delimited(...), "
        f"got {layout!r}"
    ):

        class Bad(Record, layout=layout):
            x: Annotated[str, Field(1, 2)]


@pytest.mark.parametrize("arg", ["slots", "weakref_slot"])
def test_arguments_that_need_a_new_class_are_refused(arg: str) -> None:
    with check(f"Bad: {arg}=True is not supported"):
        type(
            "Bad",
            (Record,),
            {"__annotations__": {"x": Annotated[str, Field(1, 2)]}},
            layout=Fixed(),
            **{arg: True},
        )


def test_unknown_class_argument() -> None:
    with check("Bad: dataclass() got an unexpected keyword argument 'colour'"):
        type(
            "Bad",
            (Record,),
            {"__annotations__": {"x": Annotated[str, Field(1, 2)]}},
            layout=Fixed(),
            colour=True,
        )


def test_dataclass_field_order_error() -> None:
    with check("Bad: non-default argument 'b' follows default argument"):

        class Bad(Record, layout=Fixed()):
            a: Annotated[str, Field(1, 2)] = ""
            b: Annotated[str, Field(3, 4)]  # type: ignore[misc]


def test_dataclass_mutable_default_error() -> None:
    with check("Bad: mutable default <class 'list'> for field x is not allowed"):
        type(
            "Bad",
            (Record,),
            {"__annotations__": {"x": Annotated[str, Field(1, 2)]}, "x": []},
            layout=Fixed(),
        )


def test_record_subclass_needs_its_own_layout() -> None:
    class Parent(Record, layout=Fixed()):
        x: Annotated[str, Field(1, 2)]

    with check("Child: a record needs a layout"):

        class Child(Parent):
            y: Annotated[str, Field(3, 4)] = ""


# -- things that are allowed -----------------------------------------------------------


def test_record_subclass_is_a_dataclass() -> None:
    class Plain(Record, layout=Fixed()):
        x: Annotated[str, Field(1, 2)]
        y: Annotated[int, Field(3, 4)] = 0

    assert Plain.parse("ab12") == Plain(x="ab", y=12)
    assert [f.name for f in fields(Plain)] == ["x", "y"]
    assert is_dataclass(Plain)  # last: it narrows Plain's type for mypy


def test_class_arguments_go_to_dataclass() -> None:
    class Frozen(Record, layout=Fixed(), frozen=True, kw_only=True, order=True):
        x: Annotated[str, Field(1, 2)]

    rec = Frozen.parse("ab")
    assert rec == Frozen(x="ab")
    assert rec < Frozen(x="cd")
    with pytest.raises(AttributeError):
        rec.x = "cd"  # type: ignore[misc]


def test_record_subclass_with_the_parents_layout() -> None:
    class Parent(Record, layout=Fixed()):
        x: Annotated[str, Field(1, 2)]

    class Child(Parent, layout=schema_of(Parent).layout):
        y: Annotated[str, Field(3, 4)] = ""

    assert Child.parse("abcd") == Child("ab", "cd")
    assert schema_of(Child).length == 4
    assert schema_of(Parent).length == 2
    assert Parent.parse("ab") == Parent("ab")


def test_optional_spellings_and_type_aliases() -> None:
    type Cents = Annotated[Decimal, Field(5, 8, implied_decimals=2, pad="0")]

    class Spellings(Record, layout=Fixed()):
        a: Optional[Annotated[str, Field(1, 2)]]  # noqa: UP045
        b: Annotated[str, Field(3, 4)] | None
        c: Cents | None

    assert Spellings.parse("    0123") == Spellings(None, None, Decimal("1.23"))


# -- schema_of -------------------------------------------------------------------------


def test_schema_public_members() -> None:
    layout = Fixed(length=20)

    class Gappy(Record, layout=layout):
        b: Annotated[str, Field(6, 8)]
        a: Annotated[str, Field(3, 4)]
        c: Annotated[str, Field(9, 12)]

    schema = schema_of(Gappy)
    assert schema.record_type is Gappy
    assert schema.layout is layout
    assert schema.length == 20
    assert schema.gaps() == [(1, 2), (5, 5), (13, 20)]


def test_no_gaps_and_derived_length() -> None:
    class Dense(Record, layout=Fixed()):
        a: Annotated[str, Field(1, 4)]
        b: Annotated[str, Field(5, 9)]

    assert schema_of(Dense).gaps() == []
    assert schema_of(Dense).length == 9


@pytest.mark.parametrize("cls", [int, Record])
def test_schema_of_a_non_record(cls: type) -> None:
    with pytest.raises(TypeError, match="is not a record class; subclass Record with layout="):
        schema_of(cls)


# -- milestone 3 options -----------------------------------------------------------------


@pytest.mark.parametrize("tp", [int, Decimal, float])
def test_signed_must_be_a_known_style(tp: type) -> None:
    bad: Any = "both"
    with check("Bad.x: signed must be 'minus', 'leading', 'trailing' or 'overpunch', got 'both'"):

        class Bad(Record, layout=Delimited()):
            x: Annotated[tp, Field(signed=bad)]  # type: ignore[valid-type]


@pytest.mark.parametrize(
    ("tp", "name"),
    [(str, "str"), (bool, "bool"), (date, "date"), (Literal["a", "b"], "Literal['a', 'b']")],
)
def test_signed_only_on_numbers(tp: Any, name: str) -> None:
    with check(
        "Bad.x: signed only applies to int, Decimal and float fields, and an Enum or "
        f"Literal of int values, not {name}"
    ):

        class Bad(Record, layout=Delimited()):
            x: Annotated[tp, Field(signed="leading")]


@pytest.mark.parametrize("options", [Field(true_values=("J",)), Field(false_values=("N",))])
def test_true_false_values_only_on_bool(options: Field) -> None:
    with check("Bad.x: true_values and false_values only apply to bool fields, not str"):

        class Bad(Record, layout=Delimited()):
            x: Annotated[str, options]


def _ANY(value: Any) -> Any:  # an invalid value the type checker shouldn't flag
    return value


@pytest.mark.parametrize(
    ("options", "message"),
    [
        (Field(true_values=()), "true_values must be a non-empty tuple of strings, got ()"),
        (Field(true_values=_ANY("Y")), "true_values must be a non-empty tuple of strings, got 'Y'"),
        (
            Field(false_values=_ANY(("N", 0))),
            "false_values must be a non-empty tuple of strings, got ('N', 0)",
        ),
        (
            Field(false_values=("N", "")),
            "false_values can't contain '': a blank field never reaches the converter",
        ),
        (
            Field(true_values=("Y", "x"), false_values=("X",)),
            "'x' is in both true_values and false_values (they are compared ignoring case)",
        ),
    ],
)
def test_bool_values(options: Field, message: str) -> None:
    with check(f"Bad.x: {message}"):

        class Bad(Record, layout=Delimited()):
            x: Annotated[bool, options]


class Mixed(enum.Enum):
    A = "a"
    ONE = 1


class Flagged(enum.Enum):
    YES = True
    NO = False


class Empty(enum.Enum):
    pass


@pytest.mark.parametrize(
    ("tp", "message"),
    [
        (Mixed, "Mixed values must be all str or all int, got 'a', 1"),
        (Flagged, "Flagged values must be all str or all int, got True, False"),
        (Empty, "enum Empty has no members"),
        (Literal["a", 1], "Literal values must be all str or all int, got 'a', 1"),
        (Literal[True], "Literal values must be all str or all int, got True"),
        (Literal["a", None], "Literal values must be all str or all int, got 'a', None"),
    ],
)
def test_choice_values(tp: Any, message: str) -> None:
    with check(f"Bad.x: {message}"):

        class Bad(Record, layout=Delimited()):
            x: tp


class Delta(enum.IntEnum):
    DOWN = -1
    UP = 1


@pytest.mark.parametrize(("tp", "name"), [(Delta, "Delta"), (Literal[0, -2], "Literal[0, -2]")])
def test_negative_choices_need_signed(tp: Any, name: str) -> None:
    with check(
        f"Bad.x: {name} has the negative value {-1 if tp is Delta else -2}, which an "
        'unsigned field can\'t hold; set signed="minus" (or another signed style)'
    ):

        class Bad(Record, layout=Delimited()):
            x: tp

    class Good(Record, layout=Delimited()):
        x: Annotated[tp, Field(signed="minus")]

    assert schema_of(Good)


@pytest.mark.parametrize("tp", [Delta, Literal[1, 2]])
@pytest.mark.parametrize("style", ["minus", "leading", "trailing", "overpunch"])
def test_int_choices_take_any_signed_style(tp: Any, style: Any) -> None:
    class Good(Record, layout=Delimited()):
        x: Annotated[tp, Field(signed=style)]

    assert schema_of(Good)


class Noop:
    def parse(self, text: str) -> str:
        return text

    def format(self, value: str) -> str:
        return value


@pytest.mark.parametrize("converter", [str, object(), 5])
def test_converter_needs_parse_and_format(converter: Any) -> None:
    with check(f"Bad.x: converter must have parse() and format() methods, got {converter!r}"):

        class Bad(Record, layout=Delimited()):
            x: Annotated[str, Field(converter=converter)]


@pytest.mark.parametrize(
    ("options", "names"),
    [
        (Field(fmt="%Y"), "fmt"),
        (Field(implied_decimals=2), "implied_decimals"),
        (Field(signed="leading"), "signed"),
        (Field(true_values=("J",), false_values=("N",)), "true_values, false_values"),
    ],
)
def test_converter_replaces_builtin_options(options: Field, names: str) -> None:
    options = Field(
        **{f.name: getattr(options, f.name) for f in fields(options)} | {"converter": Noop()}
    )
    with check(
        f"Bad.x: {names} can't be combined with a converter, which replaces the built-in "
        "conversion; handle it in the converter"
    ):

        class Bad(Record, layout=Delimited()):
            x: Annotated[Decimal, options]


def test_converter_makes_any_annotation_supported() -> None:
    class Fine(Record, layout=Delimited()):
        x: Annotated[list[int], Field(converter=Noop())]

    assert schema_of(Fine).record_type is Fine


def test_field_repr_shows_only_what_is_set() -> None:
    assert repr(Field()) == "Field()"
    assert repr(Field(1, 4, pad="0")) == "Field(1, 4, pad='0')"
    assert repr(Field(end=4)) == "Field(None, 4)"
    assert (
        repr(Field(column="E-Mail", signed="leading")) == "Field(column='E-Mail', signed='leading')"
    )
