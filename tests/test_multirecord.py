"""MultiRecord: dispatch on a discriminator, unknown types, errors, writing, and checks."""

import io
import re
from dataclasses import fields, replace
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any

import pytest

from models import (
    ACH_RECORDS,
    ACH_TYPES,
    BatchControl,
    Entry,
    FileControl,
    FileHeader,
    ach,
)
from punchcard import (
    Delimited,
    ErrorGroup,
    Field,
    Fixed,
    FormatError,
    MultiRecord,
    ParseError,
    RawLine,
    Record,
    SchemaError,
)

FIXTURE = Path(__file__).parent / "fixtures" / "ach.txt"
LINES = FIXTURE.read_text(encoding="utf-8").splitlines(keepends=True)
ADDENDA = LINES[3].rstrip("\n")


# -- Fixed: the ACH fixture --------------------------------------------------------------


class TestFixedRead:
    def test_each_line_is_parsed_by_its_type(self) -> None:
        assert list(ach("skip").read(FIXTURE)) == ACH_RECORDS

    def test_unknown_type_is_an_error_by_default(self) -> None:
        with pytest.raises(ParseError) as caught:
            list(ach().read(FIXTURE))
        assert str(caught.value) == (
            "line 4: unknown record type '7' in cols 1-1; expected one of '1', '5', '6', '8', '9'"
        )
        assert caught.value.raw == ADDENDA

    def test_unknown_type_as_raw_line(self) -> None:
        records = list(ach("raw").read(FIXTURE))
        assert records[3] == RawLine(4, ADDENDA)
        assert [r for r in records if not isinstance(r, RawLine)] == ACH_RECORDS

    def test_match_on_the_records(self) -> None:
        credits = Decimal(0)
        for rec in ach("skip").read(FIXTURE):
            match rec:
                case Entry(transaction_code=22, amount=amount):
                    credits += amount
                case FileControl(total_credit=total):
                    assert credits == total
        assert credits == Decimal("1500.00")

    def test_the_type_code_is_stripped(self) -> None:
        class Short(Record, layout=Fixed(length=6)):
            code: Annotated[str, Field(1, 3)]
            n: Annotated[int, Field(4, 6)]

        multi = MultiRecord(Field(1, 3), {"AB": Short})
        # The code is stripped for the lookup; the record keeps its own text.
        assert list(multi.read([" AB  1\n", "AB   2\n"])) == [Short(" AB", 1), Short("AB", 2)]

    def test_line_errors_are_reported_with_the_type_that_parsed_them(self) -> None:
        bad = LINES[2][:29] + "00001X0000" + LINES[2][39:]
        with pytest.raises(ParseError) as caught:
            list(ach("skip").read([*LINES[:2], bad]))
        assert str(caught.value) == (
            "line 3, field 'amount' (cols 30-39): could not parse '00001X0000' as Decimal"
        )
        assert caught.value.record_type is Entry

    def test_const_is_still_enforced(self) -> None:
        # §13.2: a const field is checked on read even when the discriminator matched.
        class Versioned(Record, layout=Fixed(length=3)):
            kind: Annotated[str, Field(1, 1)]
            version: Annotated[str, Field(2, 3, const=True)] = "v2"

        multi = MultiRecord(Field(1, 1), {"V": Versioned})
        assert list(multi.read(["Vv2"])) == [Versioned("V")]
        with pytest.raises(ParseError, match=r"field 'version'.*expected constant 'v2', got 'v1'"):
            list(multi.read(["Vv1"]))

    def test_empty_lines(self) -> None:
        lines = ["\n", LINES[0], "\r\n"]
        assert list(ach().read(lines)) == ACH_RECORDS[:1]
        with pytest.raises(ParseError, match=r"^line 1: unknown record type '' in cols 1-1"):
            list(ach().read(lines, skip_blank=False))

    def test_errors_skip(self) -> None:
        reader = ach().read(LINES, errors="skip")
        assert list(reader) == ACH_RECORDS
        assert [str(e) for e in reader.errors] == [
            "line 4: unknown record type '7' in cols 1-1; expected one of '1', '5', '6', '8', '9'"
        ]

    def test_on_unknown_skip_is_not_an_error(self) -> None:
        reader = ach("skip").read(LINES, errors="skip")
        assert list(reader) == ACH_RECORDS
        assert reader.errors == []

    def test_errors_collect(self) -> None:
        bad = LINES[5][:4] + "00000x" + LINES[5][10:]
        reader = ach("raw").read([*LINES[:5], bad, LINES[6]], errors="collect")
        with pytest.raises(ErrorGroup) as caught:
            list(reader)
        assert [e.line_no for e in caught.value.exceptions] == [6]
        assert [type(r).__name__ for r in reader.records] == [
            "FileHeader",
            "BatchHeader",
            "Entry",
            "RawLine",
            "Entry",
            "FileControl",
        ]

    def test_closing_the_reader_closes_the_file(self) -> None:
        with ach("skip").read(FIXTURE) as rows:
            assert next(rows) == ACH_RECORDS[0]
        with pytest.raises(StopIteration):
            next(rows)

    def test_invalid_errors_mode(self) -> None:
        bad: Any = "ignore"
        with pytest.raises(ValueError, match="errors must be 'raise', 'skip' or 'collect'"):
            ach().read(LINES, errors=bad)


class TestFixedWrite:
    def test_raw_lines_pass_through_unchanged(self, tmp_path: Path) -> None:
        path = tmp_path / "out.ach"
        records = list(ach("raw").read(FIXTURE))
        assert ach().write(path, records) == 7
        assert path.read_bytes() == FIXTURE.read_bytes()

    def test_each_record_is_formatted_by_its_class(self) -> None:
        out = io.StringIO()
        records: list[Any] = [*ACH_RECORDS[:3], RawLine(4, ADDENDA), *ACH_RECORDS[3:]]
        ach().write(out, records, newline="\r\n")
        assert out.getvalue() == "".join(line.replace("\n", "\r\n") for line in LINES)

    def test_a_type_not_in_types_is_a_format_error(self) -> None:
        class Other(Record, layout=Fixed()):
            x: Annotated[str, Field(1, 1)]

        out = io.StringIO()
        records: list[Any] = [ACH_RECORDS[0], Other("x")]
        with pytest.raises(FormatError) as caught:
            ach().write(out, records)
        assert str(caught.value) == (
            "line 2: Other is not one of this MultiRecord's types "
            "(BatchControl, BatchHeader, Entry, FileControl, FileHeader)"
        )
        assert out.getvalue() == LINES[0]

    def test_a_subclass_is_not_its_parent(self) -> None:
        class Special(BatchControl, layout=Fixed(length=94), kw_only=True):
            pass

        control = ACH_RECORDS[4]
        assert isinstance(control, BatchControl)
        special = Special(**{f.name: getattr(control, f.name) for f in fields(control) if f.init})
        with pytest.raises(FormatError, match="Special is not one of this MultiRecord's types"):
            ach().write(io.StringIO(), [special])

    def test_record_errors_carry_the_line_number(self) -> None:
        entry = ACH_RECORDS[2]
        assert isinstance(entry, Entry)
        bad = replace(entry, amount=Decimal("-1"))
        with pytest.raises(FormatError, match=r"^line 2, field 'amount' \(cols 30-39\): negative"):
            ach().write(io.StringIO(), [ACH_RECORDS[0], bad])

    def test_invalid_newline(self) -> None:
        with pytest.raises(ValueError, match="newline must be one of"):
            ach().write(io.StringIO(), [], newline="\n\n")

    def test_write_nothing(self) -> None:
        assert ach().write(io.StringIO(), []) == 0


class TestFixedLengths:
    class Short(Record, layout=Fixed(length=5)):
        kind: Annotated[str, Field(1, 1, const=True)] = "S"
        n: Annotated[int, Field(2, 5)] = 0

    class Long(Record, layout=Fixed(length=8)):
        kind: Annotated[str, Field(1, 1, const=True)] = "L"
        text: Annotated[str, Field(2, 8)] = ""

    def test_types_of_different_declared_lengths(self) -> None:
        multi = MultiRecord[TestFixedLengths.Short | TestFixedLengths.Long](
            Field(1, 1), {"S": self.Short, "L": self.Long}
        )
        assert list(multi.read(["S   7\n", "Lab\n"])) == [self.Short(n=7), self.Long(text="ab")]
        out = io.StringIO()
        multi.write(out, [self.Short(n=7), self.Long(text="ab")])
        assert out.getvalue() == "S   7\nLab     \n"

    def test_derived_lengths_must_agree(self) -> None:
        class Derived(Record, layout=Fixed()):
            kind: Annotated[str, Field(1, 1)]
            text: Annotated[str, Field(2, 3)]

        with pytest.raises(
            SchemaError,
            match=re.escape(
                "MultiRecord Fixed types of different lengths must each declare "
                "Fixed(length=...); Derived doesn't"
            ),
        ):
            MultiRecord(Field(1, 1), {"S": self.Short, "D": Derived})

    def test_equal_derived_lengths_are_fine(self) -> None:
        class A(Record, layout=Fixed()):
            kind: Annotated[str, Field(1, 1)]

        class B(Record, layout=Fixed()):
            kind: Annotated[str, Field(1, 1)]

        multi = MultiRecord(Field(1, 1), {"A": A, "B": B})
        assert list(multi.read(["A\n", "B\n"])) == [A("A"), B("B")]


# -- Delimited ---------------------------------------------------------------------------


class Head(Record, layout=Delimited()):
    kind: str
    title: str


class Item(Record, layout=Delimited()):
    kind: str
    qty: int
    note: str | None = None


DELIMITED = MultiRecord[Head | Item](1, {"H": Head, "I": Item})


class TestDelimited:
    def test_read(self) -> None:
        lines = ["H,Orders\n", "I,3,\n", 'I,4,"two\n', 'lines"\n']
        assert list(DELIMITED.read(lines)) == [
            Head("H", "Orders"),
            Item("I", 3),
            Item("I", 4, "two\nlines"),
        ]

    def test_write(self) -> None:
        out = io.StringIO()
        assert DELIMITED.write(out, [Head("H", "a,b"), Item("I", 1, "x"), RawLine(9, "Z,raw")]) == 3
        assert out.getvalue() == 'H,"a,b"\nI,1,x\nZ,raw\n'

    def test_discriminator_in_another_column(self) -> None:
        class Code(Record, layout=Delimited(sep="|")):
            id: int
            kind: str

        class Note(Record, layout=Delimited(sep="|")):
            id: int
            kind: str
            text: str

        multi = MultiRecord[Code | Note](2, {"C": Code, "N": Note})
        assert list(multi.read(["1|C\n", "2| N |hi\n"])) == [Code(1, "C"), Note(2, "N", "hi")]

    def test_unknown_type(self) -> None:
        with pytest.raises(ParseError) as caught:
            list(DELIMITED.read(["H,a\n", "X,b,c\n"]))
        assert (
            str(caught.value)
            == "line 2: unknown record type 'X' in column 1; expected one of 'H', 'I'"
        )
        assert caught.value.raw == "X,b,c"

    def test_unknown_type_as_raw_line_keeps_the_whole_record(self) -> None:
        multi = MultiRecord(1, {"H": Head}, on_unknown="raw")
        assert list(multi.read(['X,"a\n', 'b"\n'])) == [RawLine(1, 'X,"a\nb"')]

    def test_malformed_line(self) -> None:
        reader = DELIMITED.read(['H,"a"x\n', "I,1,\n"], errors="skip")
        assert list(reader) == [Item("I", 1)]
        assert [str(e) for e in reader.errors] == [
            "line 1: malformed line: ',' expected after '\"'"
        ]

    def test_row_too_short_for_the_discriminator(self) -> None:
        class Third(Record, layout=Delimited()):
            a: str
            b: str
            c: str

        multi = MultiRecord[Third](3, {"x": Third}, on_unknown="skip")
        reader = multi.read(["a\n", "a,b\n", "a,b,x\n"], errors="skip")
        assert list(reader) == [Third("a", "b", "x")]
        assert [str(e) for e in reader.errors] == [
            "line 1: expected the record type in column 3, but the line has 1 column",
            "line 2: expected the record type in column 3, but the line has 2 columns",
        ]

    def test_empty_lines(self) -> None:
        assert list(DELIMITED.read(["\n", "H,a\n"])) == [Head("H", "a")]
        with pytest.raises(ParseError, match=r"^line 1: unknown record type '' in column 1"):
            list(DELIMITED.read(["\n", "H,a\n"], skip_blank=False))

    def test_row_errors_come_from_the_type(self) -> None:
        with pytest.raises(ParseError) as caught:
            list(DELIMITED.read(["I,x,\n"]))
        assert str(caught.value) == "line 1, field 'qty' (column 2): could not parse 'x' as int"
        assert caught.value.record_type is Item

    def test_errors_collect(self) -> None:
        reader = DELIMITED.read(["H,a\n", "I,x,\n", "I,2\n", "Q\n"], errors="collect")
        with pytest.raises(ErrorGroup) as caught:
            list(reader)
        assert str(caught.value) == "3 lines could not be read (3 sub-exceptions)"
        assert reader.records == [Head("H", "a")]


# -- checks when the MultiRecord is created ----------------------------------------------


class Text(Record, layout=Fixed(length=4)):
    text: Annotated[str, Field(1, 4)]


class Row(Record, layout=Delimited()):
    a: str
    b: str


class Piped(Record, layout=Delimited(sep="|")):
    a: str
    b: str


class WithHeader(Record, layout=Delimited(header=True)):
    a: str
    b: str


_NOT_A_MAPPING = "MultiRecord types must be a non-empty mapping of type codes to record classes"
_BAD_CODE = (
    "MultiRecord type codes must be non-empty strings without surrounding spaces "
    "(the code read from a line is stripped)"
)
_FIXED_NEEDS = (
    "MultiRecord of Fixed types needs discriminator=Field(start, end) with no other options"
)
_SPAN = "MultiRecord discriminator needs 1 <= start <= end (1-based, inclusive)"
_DELIMITED_NEEDS = "MultiRecord of Delimited types needs a 1-based column number as discriminator"


@pytest.mark.parametrize(
    ("discriminator", "types", "message"),
    [
        (Field(1, 1), {}, f"{_NOT_A_MAPPING}, got {{}}"),
        (Field(1, 1), [Text], f"{_NOT_A_MAPPING}, got [<class"),
        (Field(1, 1), {1: Text}, f"{_BAD_CODE}, got 1"),
        (Field(1, 1), {"": Text}, f"{_BAD_CODE}, got ''"),
        (Field(1, 1), {" A": Text}, f"{_BAD_CODE}, got ' A'"),
        (
            Field(1, 1),
            {"A": str},
            "MultiRecord type 'A' must be a Record subclass, got <class 'str'>",
        ),
        (
            Field(1, 1),
            {"A": Text, "B": Row},
            "MultiRecord types must all be Fixed or all be Delimited, "
            "got Text (Fixed), Row (Delimited)",
        ),
        (1, {"A": Text}, f"{_FIXED_NEEDS}, got 1"),
        (Field(1, 1, strip=False), {"A": Text}, f"{_FIXED_NEEDS}, got Field(1, 1, strip=False)"),
        (Field(1), {"A": Text}, f"{_SPAN}, got start=1, end=None"),
        (Field(0, 1), {"A": Text}, f"{_SPAN}, got start=0, end=1"),
        (Field(3, 2), {"A": Text}, f"{_SPAN}, got start=3, end=2"),
        (
            Field(4, 5),
            {"A": Text},
            "MultiRecord discriminator ends at column 5, past the length 4 of Text",
        ),
        (Field(1, 1), {"A": Row}, f"{_DELIMITED_NEEDS}, got Field(1, 1)"),
        (0, {"A": Row}, f"{_DELIMITED_NEEDS}, got 0"),
        (True, {"A": Row}, f"{_DELIMITED_NEEDS}, got True"),
        (3, {"A": Row}, "MultiRecord discriminator is column 3, but Row has only 2 columns"),
        (
            1,
            {"A": Row, "B": WithHeader},
            "MultiRecord types can't have a header (a mixed file has no single header row), "
            "but WithHeader has Delimited(header=True)",
        ),
        (
            1,
            {"A": Row, "B": Piped},
            "MultiRecord Delimited types must split lines the same way, but their sep differs: "
            "Row ',', Piped '|'",
        ),
    ],
)
def test_checks(discriminator: Any, types: Any, message: str) -> None:
    with pytest.raises(SchemaError, match=re.escape(message)):
        MultiRecord(discriminator, types)


def test_on_unknown_must_be_known() -> None:
    bad: Any = "ignore"
    with pytest.raises(
        SchemaError, match="MultiRecord on_unknown must be 'error', 'skip' or 'raw', got 'ignore'"
    ):
        MultiRecord(Field(1, 1), {"A": Text}, on_unknown=bad)


def test_one_class_under_several_codes() -> None:
    multi = MultiRecord(Field(1, 1), {"A": Text, "B": Text})
    assert list(multi.read(["A\n", "B\n"])) == [Text("A"), Text("B")]


# -- a const field at the discriminator must match its code (§5.6) ------------------------


class Coded(Record, layout=Fixed(length=4)):
    code: Annotated[int, Field(1, 2, const=True, pad="0")] = 6
    text: Annotated[str, Field(3, 4)] = ""


class CodedRow(Record, layout=Delimited()):
    a: str
    kind: Annotated[str, Field(const=True)] = "K"


@pytest.mark.parametrize(
    ("discriminator", "types", "message"),
    [
        # Regression: Entry's record_type is "6"; registered as "5", it was accepted and
        # its own output then read back as a BatchHeader line.
        (
            Field(1, 1),
            {"5": Entry},
            "MultiRecord type '5' is Entry, but its constant field 'record_type' at the "
            "discriminator (cols 1-1) writes '6'; the code and the constant must agree",
        ),
        # The same class under two codes: at least one disagrees with its constant.
        (Field(1, 1), {"6": Entry, "X": Entry}, "MultiRecord type 'X' is Entry"),
        # The code is compared with the written text: a zero-padded 6 is "06".
        (
            Field(1, 2),
            {"6": Coded},
            "constant field 'code' at the discriminator (cols 1-2) writes '06'",
        ),
        (2, {"X": CodedRow}, "constant field 'kind' at the discriminator (column 2) writes 'K'"),
    ],
)
def test_const_at_the_discriminator_must_match_the_code(
    discriminator: Any, types: Any, message: str
) -> None:
    with pytest.raises(SchemaError, match=re.escape(message)):
        MultiRecord(discriminator, types)


def test_const_matching_the_code_round_trips() -> None:
    multi = MultiRecord[Coded](Field(1, 2), {"06": Coded})
    assert multi.write(out := io.StringIO(), [Coded(text="ab")]) == 1
    assert list(multi.read(out.getvalue().splitlines())) == [Coded(text="ab")]
    rows = MultiRecord[CodedRow](2, {"K": CodedRow})
    assert list(rows.read(["x,K"])) == [CodedRow("x")]


@pytest.mark.parametrize("discriminator", [Field(1, 1), Field(2, 2), Field(1, 3)])
def test_const_not_exactly_at_the_discriminator_is_not_compared(discriminator: Field) -> None:
    MultiRecord(discriminator, {"Z": Coded})  # Coded's const is at cols 1-2


def test_const_default_that_cannot_be_written() -> None:
    class Broken(Record, layout=Fixed(length=2)):
        code: Annotated[int, Field(1, 1, const=True)] = 42

    with pytest.raises(
        SchemaError,
        match=r"^MultiRecord can't write the constant at the discriminator of Broken: "
        r"field 'code' \(cols 1-1\): '42' is 2 characters, field width is 1$",
    ):
        MultiRecord(Field(1, 1), {"4": Broken})


def test_types_are_copied() -> None:
    types = dict(ACH_TYPES)
    multi = MultiRecord(Field(1, 1), types)
    types.clear()
    assert list(multi.read(LINES[:1])) == [FileHeader(**vars(ACH_RECORDS[0]))]
