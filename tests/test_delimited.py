"""Delimited records: conversion, nulls, quoting, headers, columns, files and errors."""

import io
import tracemalloc
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any

import pytest

from models import Customer, Ledger
from punchcard import Delimited, Field, FormatError, ParseError, Record, schema_of

FIXTURES = Path(__file__).parent / "fixtures"

LEDGER = Ledger("A-1", 3, Decimal("12.50"), Decimal("0.99"), date(2026, 12, 6), "first", 7)
LEDGER_LINE = "A-1,3,12.50,99,2026-12-06,first,7"

ANN = Customer(1, "Ann", date(2026, 1, 5), "ann@example.com")
BOB = Customer(2, "Bob", date(2026, 2, 6))


def lines(text: str) -> list[str]:
    return text.splitlines(keepends=True)


# -- parse and format --------------------------------------------------------------------


def test_parse_and_format() -> None:
    assert Ledger.parse(LEDGER_LINE) == LEDGER
    assert Ledger.format(LEDGER) == LEDGER_LINE


@pytest.mark.parametrize("ending", ["\n", "\r\n", "\r"])
def test_parse_ignores_the_line_ending(ending: str) -> None:
    assert Ledger.parse(LEDGER_LINE + ending) == LEDGER


def test_fields_need_no_field_annotation() -> None:
    class Plain(Record, layout=Delimited()):
        a: str
        b: int

    assert Plain.parse("x,1") == Plain("x", 1)


def test_schema_has_no_length_or_gaps() -> None:
    schema = schema_of(Ledger)
    assert schema.length is None
    assert schema.gaps() == []
    assert schema.layout == Delimited()


@pytest.mark.parametrize("sep", ["\t", ";", "|"])
def test_other_separators(sep: str) -> None:
    class Sep(Record, layout=Delimited(sep=sep)):
        a: str
        b: int

    line = Sep.format(Sep("x", 1))
    assert line == f"x{sep}1"
    assert Sep.parse(line) == Sep("x", 1)


# -- conversion (§6, Milestone 1 rows) ---------------------------------------------------


class TestConversion:
    def test_str(self) -> None:
        assert Ledger.parse("  spaced out  ,3,1,1,2026-12-06,,").ref == "spaced out"
        assert Ledger.format(replace(LEDGER, ref="")).startswith(",3,")

    def test_int(self) -> None:
        assert Ledger.parse("a, 0042 ,1,1,2026-12-06,,").qty == 42
        with pytest.raises(ParseError, match=r"field 'qty' \(column 2\): could not parse '4 2'"):
            Ledger.parse("a,4 2,1,1,2026-12-06,,")
        with pytest.raises(FormatError, match="negative value -1 in an unsigned field"):
            Ledger.format(replace(LEDGER, qty=-1))

    def test_decimal(self) -> None:
        assert str(Ledger.parse("a,1,0012.340,1,2026-12-06,,").amount) == "12.340"
        with pytest.raises(ParseError, match=r"could not parse '1e5' as Decimal$"):
            Ledger.parse("a,1,1e5,1,2026-12-06,,")

    def test_implied_decimals(self) -> None:
        assert Ledger.parse("a,1,1,12345,2026-12-06,,").cents == Decimal("123.45")
        assert Ledger.format(replace(LEDGER, cents=Decimal("1.5"))).split(",")[3] == "150"
        with pytest.raises(FormatError, match=r"1.234 has more than 2 decimal places"):
            Ledger.format(replace(LEDGER, cents=Decimal("1.234")))

    def test_date(self) -> None:
        assert Ledger.parse("a,1,1,1,2026-12-06,,").posted == date(2026, 12, 6)
        with pytest.raises(ParseError, match=r"could not parse '20261206' as date"):
            Ledger.parse("a,1,1,1,20261206,,")
        assert Customer.parse("1|Ann|01/05/2026|").signup == date(2026, 1, 5)
        assert Customer.format(BOB) == "2|Bob|02/06/2026|"

    def test_wrong_type_on_write(self) -> None:
        bad: Any = "3"
        with pytest.raises(FormatError, match=r"field 'qty' \(column 2\): expected int, got str"):
            Ledger.format(replace(LEDGER, qty=bad))

    def test_strip_false_keeps_whitespace(self) -> None:
        class Raw(Record, layout=Delimited()):
            text: Annotated[str, Field(strip=False)]
            n: int

        assert Raw.parse("  a  , 1 ") == Raw("  a  ", 1)
        assert Raw.format(Raw("  a  ", 1)) == "  a  ,1"


# -- null handling (§6) ------------------------------------------------------------------


class TestNulls:
    def test_none_writes_an_empty_field_and_reads_back(self) -> None:
        sparse = replace(LEDGER, memo=None, batch=None)
        line = Ledger.format(sparse)
        assert line == "A-1,3,12.50,99,2026-12-06,,"
        assert Ledger.parse(line) == sparse

    def test_blank_optional_reads_as_none(self) -> None:
        rec = Ledger.parse("a,1,1,1,2026-12-06,  ,   ")
        assert (rec.memo, rec.batch) == (None, None)

    def test_missing_trailing_optional_columns_are_an_error(self) -> None:
        with pytest.raises(ParseError, match=r"^expected 7 columns, got 5$"):
            Ledger.parse("a,1,1,1,2026-12-06")

    def test_blank_required_str_reads_as_empty(self) -> None:
        assert Ledger.parse(",1,1,1,2026-12-06,,").ref == ""

    def test_blank_required_non_str_without_default_is_an_error(self) -> None:
        with pytest.raises(
            ParseError,
            match=r"field 'qty' \(column 2\): no value in ' ' and the field is required",
        ):
            Ledger.parse("a, ,1,1,2026-12-06,,")

    def test_blank_required_non_str_uses_the_default(self) -> None:
        class Defaulted(Record, layout=Delimited()):
            name: str
            count: int = 1

        assert Defaulted.parse("a,") == Defaulted("a", 1)

    def test_null_values(self) -> None:
        class Nullable(Record, layout=Delimited()):
            required: Annotated[str, Field(null_values=("NULL",))]
            optional: Annotated[str | None, Field(null_values=("", "NULL"))]

        assert Nullable.parse("NULL,NULL") == Nullable("NULL", None)
        assert Nullable.parse(",") == Nullable("", None)

    def test_single_empty_column_round_trips(self) -> None:
        class One(Record, layout=Delimited()):
            text: str

        class OneOptional(Record, layout=Delimited()):
            text: str | None

        assert One.format(One("")) == '""'
        assert One.parse('""') == One("")
        assert OneOptional.parse(OneOptional.format(OneOptional(None))) == OneOptional(None)


# -- quoting -----------------------------------------------------------------------------


class Note(Record, layout=Delimited()):
    text: str
    n: int


class TestQuoting:
    @pytest.mark.parametrize(
        ("value", "line"),
        [
            ("a,b", '"a,b",1'),
            ('say "hi"', '"say ""hi""",1'),
            ("two\nlines", '"two\nlines",1'),
            ("cr\rhere", '"cr\rhere",1'),
            ("plain", "plain,1"),
        ],
    )
    def test_minimal(self, value: str, line: str) -> None:
        assert Note.format(Note(value, 1)) == line
        assert Note.parse(line) == Note(value, 1)

    def test_all(self) -> None:
        class All(Record, layout=Delimited(quoting="all")):
            text: str
            n: int
            maybe: int | None = None

        assert All.format(All("a", 1)) == '"a","1",""'
        assert All.parse('"a","1",""') == All("a", 1)

    def test_nonnumeric_leaves_numbers_unquoted(self) -> None:
        class Mixed(Record, layout=Delimited(quoting="nonnumeric")):
            text: str
            n: int
            amount: Annotated[Decimal, Field(implied_decimals=2)]
            when: date
            maybe: int | None = None

        line = Mixed.format(Mixed("a", 1, Decimal("1.50"), date(2026, 12, 6)))
        assert line == '"a",1,150,"2026-12-06",'
        assert Mixed.parse(line) == Mixed("a", 1, Decimal("1.50"), date(2026, 12, 6))

    def test_none_with_escapechar(self) -> None:
        class Escaped(Record, layout=Delimited(quoting="none", escapechar="\\")):
            text: str
            n: int

        for value, line in [("a,b", "a\\,b,1"), ('q"q', 'q\\"q,1'), ("x\ny", "x\\\ny,1")]:
            assert Escaped.format(Escaped(value, 1)) == line
            assert Escaped.parse(line) == Escaped(value, 1)

    def test_none_without_escapechar_cannot_write_special_characters(self) -> None:
        class Bare(Record, layout=Delimited(quoting="none")):
            text: str
            n: int

        with pytest.raises(
            FormatError,
            match=r"field 'text' \(column 1\): 'a,b' contains ',', which quoting='none' "
            "can't write without an escapechar",
        ):
            Bare.format(Bare("a,b", 1))
        assert Bare.parse('"a",1') == Bare('"a"', 1)  # quotes are ordinary characters

    def test_none_cannot_write_a_lone_empty_field(self) -> None:
        class Lone(Record, layout=Delimited(quoting="none", quotechar=None)):
            text: str

        with pytest.raises(FormatError, match="cannot write the record: single empty field"):
            Lone.format(Lone(""))

    def test_escapechar_with_quoting(self) -> None:
        class Escaped(Record, layout=Delimited(escapechar="\\")):
            text: str

        # With an escapechar, quotes are escaped rather than doubled, so no quoting is needed.
        assert Escaped.format(Escaped('say "hi"')) == 'say \\"hi\\"'
        assert Escaped.parse('say \\"hi\\"') == Escaped('say "hi"')
        assert Escaped.parse('"say \\"hi\\""') == Escaped('say "hi"')
        assert Escaped.format(Escaped("a,b")) == '"a,b"'

    @pytest.mark.parametrize("line", ['"open,1', '"a"b,1'])
    def test_malformed_quoting(self, line: str) -> None:
        with pytest.raises(ParseError, match=r"^line 3: malformed line: ") as caught:
            Note.parse(line, line_no=3)
        assert caught.value.raw == line

    def test_parse_rejects_two_records(self) -> None:
        with pytest.raises(ParseError, match="the line holds 2 records, expected 1"):
            Note.parse("a,1\nb,2")


# -- columns -----------------------------------------------------------------------------


def test_too_few_and_too_many_columns() -> None:
    with pytest.raises(ParseError, match=r"^expected 2 columns, got 1$"):
        Note.parse("a")
    with pytest.raises(ParseError, match=r"^expected 2 columns, got 3$"):
        Note.parse("a,1,extra")


def test_extra_columns_ignored() -> None:
    class Lax(Record, layout=Delimited(extra_columns="ignore")):
        text: str
        n: int

    assert Lax.parse("a,1,extra,more") == Lax("a", 1)
    with pytest.raises(ParseError, match="expected 2 columns, got 1"):
        Lax.parse("a")


# -- headers -----------------------------------------------------------------------------


class TestHeader:
    def test_write_emits_the_header(self) -> None:
        out = io.StringIO()
        assert Customer.write(out, [ANN, BOB]) == 2  # the header isn't counted
        assert out.getvalue() == (
            "id|name|signup|E-Mail\n1|Ann|01/05/2026|ann@example.com\n2|Bob|02/06/2026|\n"
        )

    def test_header_is_written_even_with_no_records(self) -> None:
        out = io.StringIO()
        assert Customer.write(out, []) == 0
        assert out.getvalue() == "id|name|signup|E-Mail\n"

    def test_read_checks_and_skips_the_header(self) -> None:
        text = "id|name|signup|E-Mail\n1|Ann|01/05/2026|ann@example.com\n"
        assert list(Customer.read(lines(text))) == [ANN]

    def test_names_may_be_in_any_order_and_padded(self) -> None:
        text = " E-Mail | signup |id|name\nann@example.com|01/05/2026|1|Ann\n"
        assert list(Customer.read(lines(text))) == [ANN]

    def test_missing_column_with_a_default_uses_the_default(self) -> None:
        assert list(Customer.read(["name|id|signup\n", "Bob|2|02/06/2026\n"])) == [BOB]

    def test_missing_required_column(self) -> None:
        with pytest.raises(
            ParseError, match=r"^line 1: the header is missing columns 'id', 'signup'$"
        ):
            list(Customer.read(["name|E-Mail\n"]))

    def test_unexpected_column(self) -> None:
        with pytest.raises(ParseError, match=r"^line 1: unexpected column 'Fax' in the header$"):
            list(Customer.read(["id|name|signup|E-Mail|Fax\n"]))

    def test_unexpected_columns_ignored(self) -> None:
        class Lax(Record, layout=Delimited(header=True, extra_columns="ignore")):
            id: int
            name: str

        text = "fax,name,id,note\n555,Ann,1,x\n"
        assert list(Lax.read(lines(text))) == [Lax(1, "Ann")]

    def test_duplicate_column_in_header(self) -> None:
        with pytest.raises(ParseError, match="column 'id' appears more than once in the header"):
            list(Customer.read(["id|name|id|signup\n"]))

    def test_rows_must_match_the_header_width(self) -> None:
        text = "name|id|signup\nBob|2|02/06/2026|extra\n"
        with pytest.raises(ParseError, match=r"^line 2: expected 3 columns, got 4$"):
            list(Customer.read(lines(text)))

    def test_exact(self) -> None:
        class Exact(Record, layout=Delimited(header=True, header_match="exact")):
            id: int
            name: str

        assert list(Exact.read(["id,name\n", "1,Ann\n"])) == [Exact(1, "Ann")]
        with pytest.raises(
            ParseError,
            match=r"^line 1: header \['name', 'id'\] does not match the expected columns "
            r"\['id', 'name'\]$",
        ):
            list(Exact.read(["name,id\n", "Ann,1\n"]))

    def test_ignore(self) -> None:
        class Ignored(Record, layout=Delimited(header=True, header_match="ignore")):
            id: int
            name: str

        assert list(Ignored.read(["whatever,labels\n", "1,Ann\n"])) == [Ignored(1, "Ann")]

    def test_empty_file_and_header_only_file(self) -> None:
        assert list(Customer.read([])) == []
        assert list(Customer.read(["id|name|signup|E-Mail\n"])) == []

    def test_parse_and_format_use_declared_column_order(self) -> None:
        assert Customer.parse("1|Ann|01/05/2026|ann@example.com") == ANN
        assert Customer.format(ANN) == "1|Ann|01/05/2026|ann@example.com"

    def test_header_names_are_quoted_when_needed(self) -> None:
        class Quoted(Record, layout=Delimited(header=True)):
            amount: Annotated[int, Field(column="Amount, USD")]

        out = io.StringIO()
        Quoted.write(out, [Quoted(5)])
        assert out.getvalue() == '"Amount, USD"\n5\n'
        assert list(Quoted.read(lines(out.getvalue()))) == [Quoted(5)]


# -- reading files -----------------------------------------------------------------------


def test_read_and_write_a_file(tmp_path: Path) -> None:
    path = tmp_path / "customers.psv"
    customers = [ANN, BOB, Customer(3, "Line\nbreak | pipe", date(2026, 3, 7))]
    assert Customer.write(path, customers, newline="\r\n") == 3
    assert list(Customer.read(path)) == customers


def test_multiline_record_keeps_line_numbers_right() -> None:
    text = 'id|name|signup|E-Mail\n1|"two\nlines"|01/05/2026|\n2|Bob|13/13/2026|\n'
    with pytest.raises(ParseError, match=r"^line 4, field 'signup' \(column 3\)"):
        list(Customer.read(lines(text)))


def test_errors_report_the_first_line_and_full_text_of_a_record() -> None:
    text = 'id|name|signup|E-Mail\n1|"two\nlines"|bad|\n'
    with pytest.raises(ParseError) as caught:
        list(Customer.read(lines(text)))
    assert caught.value.line_no == 2
    assert caught.value.raw == "bad"
    assert caught.value.column_index == 3


def test_line_error_raw_is_the_whole_record() -> None:
    text = 'id|name|signup|E-Mail\n1|"two\nlines"|01/05/2026\n'
    with pytest.raises(ParseError, match=r"^line 2: expected 4 columns, got 3$") as caught:
        list(Customer.read(lines(text)))
    assert caught.value.raw == '1|"two\nlines"|01/05/2026'


def test_unterminated_quote_at_end_of_file() -> None:
    with pytest.raises(ParseError, match=r"^line 2: malformed line: unexpected end of data$") as e:
        list(Note.read(["a,1\n", '"open,2\n', "more\n"]))
    assert e.value.raw == '"open,2\nmore'


def test_empty_lines_are_skipped_and_counted() -> None:
    text = "\nid|name|signup|E-Mail\n\r\n1|Ann|01/05/2026|ann@example.com\n\n2|Bob|bad|\n"
    with pytest.raises(ParseError, match=r"^line 6, field 'signup'"):
        list(Customer.read(lines(text)))


def test_empty_lines_kept_with_skip_blank_false() -> None:
    with pytest.raises(ParseError, match=r"^line 2: expected 2 columns, got 1$"):
        list(Note.read(["a,1\n", "\n"], skip_blank=False))


def test_a_line_of_spaces_is_a_record() -> None:
    class One(Record, layout=Delimited()):
        text: str | None

    assert list(One.read(["a\n", "   \n", "\n"])) == [One("a"), One(None)]


def test_utf8_bom_is_ignored_by_default(tmp_path: Path) -> None:
    path = tmp_path / "bom.psv"
    path.write_bytes(b"\xef\xbb\xbf" + b"id|name|signup|E-Mail\n2|Bob|02/06/2026|\n")
    assert list(Customer.read(path)) == [BOB]


@pytest.mark.parametrize("first", ["id", '"id"'])
def test_header_bom_is_removed_from_a_caller_opened_file(tmp_path: Path, first: str) -> None:
    # Regression (§10): a file opened as plain utf-8 keeps the BOM, which used to give
    # "unexpected column '\ufeffid' in the header". Quoted, it left the quotes in the name.
    path = tmp_path / "bom.psv"
    path.write_bytes(b"\xef\xbb\xbf" + f"{first}|name|signup|E-Mail\n2|Bob|02/06/2026|\n".encode())
    with path.open(encoding="utf-8") as f:
        assert list(Customer.read(f)) == [BOB]
    assert list(Customer.read(["\ufeff" + f"{first}|name|signup|E-Mail\n"])) == []


def test_bom_on_a_later_line_is_data() -> None:
    class Text(Record, layout=Delimited(header=True)):
        text: str

    assert list(Text.read(["text\n", "\ufeffa\n"])) == [Text("\ufeffa")]


def test_header_is_the_first_non_empty_row_even_with_skip_blank_false() -> None:
    text = "\n\nid|name|signup|E-Mail\n2|Bob|02/06/2026|\n"
    assert list(Customer.read(lines(text), skip_blank=False)) == [BOB]


def test_reader_closes_the_file(tmp_path: Path) -> None:
    path = tmp_path / "notes.csv"
    Note.write(path, [Note("a", 1), Note("b", 2)])
    with Note.read(path) as rows:
        assert next(rows) == Note("a", 1)
    with pytest.raises(StopIteration):
        next(rows)


def test_post_init_validation_becomes_a_parse_error() -> None:
    class Checked(Record, layout=Delimited()):
        n: int

        def __post_init__(self) -> None:
            if self.n > 50:
                raise ValueError("n must be at most 50")

    with pytest.raises(ParseError, match=r"^line 2: Checked rejected the values: n must be"):
        list(Checked.read(["1\n", "99\n"]))


def test_format_errors_carry_the_column_index() -> None:
    bad: Any = None
    with pytest.raises(FormatError) as caught:
        Customer.write(io.StringIO(), [ANN, replace(ANN, name=bad)])
    error = caught.value
    assert (error.line_no, error.field, error.column_index, error.columns) == (2, "name", 2, None)
    assert str(error) == "line 2, field 'name' (column 2): None in a field that is not Optional"


def test_fixture_file() -> None:
    # Columns in a different order, CRLF endings, a quoted name, a blank email.
    rows = list(Customer.read(FIXTURES / "customers.psv"))
    assert rows == [
        Customer(1, "Ann Lee", date(2026, 1, 5), "ann@example.com"),
        Customer(2, 'Bob "Bobby" Ray', date(2026, 2, 6)),
        Customer(3, "Cy | Co", date(2026, 3, 7), "cy@example.com"),
    ]


# -- streaming ---------------------------------------------------------------------------


class Tick(Record, layout=Delimited()):
    seq: int
    price: Annotated[Decimal, Field(implied_decimals=4)]
    venue: str


@pytest.mark.slow
def test_reading_a_million_rows_uses_bounded_memory(tmp_path: Path) -> None:
    rows = 1_000_000
    path = tmp_path / "ticks.csv"
    with path.open("w") as out:
        for n in range(rows):
            out.write(f'{n},{n * 7},"X, {n % 10}"\n')

    tracemalloc.start()
    try:
        count = 0
        last = None
        for tick in Tick.read(path):
            count += 1
            last = tick
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    assert count == rows
    assert last == Tick(rows - 1, Decimal((rows - 1) * 7).scaleb(-4), "X, 9")
    assert peak < 5_000_000, f"peak traced memory {peak:,} bytes"
