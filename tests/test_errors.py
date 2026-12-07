"""Error hierarchy, attributes, and snapshot tests of ``str(error)``."""

import pickle
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Annotated

import pytest

from models import DETAIL, DETAIL_LINE, Customer, Detail, ach, detail_line
from punchcard import (
    ErrorGroup,
    Field,
    Fixed,
    FormatError,
    ParseError,
    PunchcardError,
    Record,
    SchemaError,
)
from punchcard.io import OnError


class Checked(Record, layout=Fixed()):
    n: Annotated[int, Field(1, 1)] = 0

    def __post_init__(self) -> None:
        if self.n == 2:
            raise ValueError("two is not allowed")


def parse_error(line: str, line_no: int | None = None) -> ParseError:
    with pytest.raises(ParseError) as caught:
        Detail.parse(line, line_no=line_no)
    return caught.value


def test_hierarchy() -> None:
    for kind in (SchemaError, ParseError, FormatError, ErrorGroup):
        assert issubclass(kind, PunchcardError)
    assert issubclass(ErrorGroup, ExceptionGroup)
    assert issubclass(PunchcardError, Exception)


# -- snapshots of str(ParseError) -------------------------------------------------------


def test_str_field_error_matches_the_design_doc() -> None:
    error = parse_error(detail_line(amount="00012A4567"), line_no=1043)
    assert str(error) == (
        "line 1043, field 'amount' (cols 18-27): could not parse '00012A4567' as Decimal"
    )


def test_str_field_error_without_line_number() -> None:
    error = parse_error(detail_line(effective="20261306"))
    assert str(error) == (
        "field 'effective' (cols 28-35): could not parse '20261306' as date: "
        "expected format '%Y%m%d'"
    )


def test_str_required_field_missing() -> None:
    error = parse_error(detail_line(amount=" " * 10), line_no=2)
    assert str(error) == (
        "line 2, field 'amount' (cols 18-27): no value in '          ' "
        "and the field is required (not Optional, no default)"
    )


def test_str_const_mismatch() -> None:
    error = parse_error(detail_line(record_type="9"), line_no=5)
    assert str(error) == "line 5, field 'record_type' (cols 1-1): expected constant '6', got '9'"


def test_str_line_error() -> None:
    error = parse_error(detail_line() + "EXTRA", line_no=7)
    assert str(error) == "line 7: line is 99 characters, expected 94"


def test_str_without_any_location() -> None:
    assert str(ParseError("something went wrong")) == "something went wrong"


def test_str_with_delimited_column_index() -> None:
    error = ParseError("bad", line_no=1, field="email", column_index=3)
    assert str(error) == "line 1, field 'email' (column 3): bad"


def test_str_delimited_field_error() -> None:
    lines = ["id|name|signup|E-Mail\n", "1|Ann|01/05/2026|\n", "2|Bob|2026-02-06|\n"]
    with pytest.raises(ParseError) as caught:
        list(Customer.read(lines))
    assert str(caught.value) == (
        "line 3, field 'signup' (column 3): could not parse '2026-02-06' as date: "
        "expected format '%m/%d/%Y'"
    )
    assert (caught.value.column_index, caught.value.columns) == (3, None)


def test_str_delimited_header_error() -> None:
    with pytest.raises(ParseError) as caught:
        list(Customer.read(["id|name\n"]))
    assert str(caught.value) == "line 1: the header is missing column 'signup'"


def test_str_format_error() -> None:
    with pytest.raises(FormatError) as caught:
        Detail.format(replace(DETAIL, account="x" * 17))
    assert str(caught.value) == (
        "field 'account' (cols 2-17): 'xxxxxxxxxxxxxxxxx' is 17 characters, field width is 16"
    )


# -- attributes ------------------------------------------------------------------------


def test_parse_error_attributes() -> None:
    error = parse_error(detail_line(amount="00012A4567"), line_no=1043)
    assert error.line_no == 1043
    assert error.field == "amount"
    assert error.columns == (18, 27)
    assert error.column_index is None
    assert error.raw == "00012A4567"
    assert error.record_type is Detail
    assert error.reason == "could not parse '00012A4567' as Decimal"
    assert isinstance(error.__cause__, ValueError)


def test_line_error_attributes() -> None:
    line = detail_line() + "EXTRA"
    error = parse_error(line, line_no=7)
    assert (error.field, error.columns, error.raw) == (None, None, line)


def test_format_error_attributes() -> None:
    with pytest.raises(FormatError) as caught:
        Detail.format(replace(DETAIL, amount=Decimal("-1")))
    error = caught.value
    assert error.field == "amount"
    assert error.columns == (18, 27)
    assert error.record_type is Detail
    assert error.reason == (
        'negative value -1 in an unsigned field (set signed="minus" to allow it)'
    )
    assert isinstance(error.__cause__, ValueError)


def test_with_context() -> None:
    error = ParseError("bad", field="x", columns=(1, 2), raw="ab").with_context(line_no=4)
    assert str(error) == "line 4, field 'x' (cols 1-2): bad"
    assert error.raw == "ab"


@pytest.mark.parametrize("kind", [ParseError, FormatError])
def test_errors_survive_pickling(kind: type[ParseError] | type[FormatError]) -> None:
    error = kind("bad", line_no=3, field="x", columns=(1, 2), raw="ab", record_type=Detail)
    copy = pickle.loads(pickle.dumps(error))
    assert type(copy) is kind
    assert str(copy) == str(error)
    assert (copy.line_no, copy.field, copy.columns, copy.raw, copy.record_type) == (
        3,
        "x",
        (1, 2),
        "ab",
        Detail,
    )


# -- errors="skip" / "collect" and ErrorGroup -------------------------------------------

BAD_AMOUNT = detail_line(amount="00012A4567")
BAD_DATE = detail_line(effective="20261306")


def lines_with_errors() -> list[str]:
    return [DETAIL_LINE + "\n", BAD_AMOUNT + "\n", "\n", BAD_DATE + "\n", DETAIL_LINE + "\n"]


def test_raise_stops_at_the_first_error_and_closes_the_reader(tmp_path: Path) -> None:
    path = tmp_path / "details.txt"
    path.write_text("".join(lines_with_errors()), encoding="utf-8")
    reader = Detail.read(path)
    assert next(reader) == DETAIL
    with pytest.raises(ParseError, match=r"^line 2, field 'amount'"):
        next(reader)
    with pytest.raises(StopIteration):
        next(reader)
    assert reader.errors == [] and reader.records == []


def test_skip_drops_bad_lines_and_records_their_errors() -> None:
    reader = Detail.read(lines_with_errors(), errors="skip")
    assert list(reader) == [DETAIL, DETAIL]
    assert [(e.line_no, e.field) for e in reader.errors] == [(2, "amount"), (4, "effective")]
    assert reader.records == []  # only "collect" keeps them


def test_skip_errors_fill_in_as_you_go() -> None:
    reader = Detail.read(lines_with_errors(), errors="skip")
    assert next(reader) == DETAIL
    assert reader.errors == []
    assert next(reader) == DETAIL
    assert len(reader.errors) == 2


def test_collect_raises_one_group_at_the_end() -> None:
    reader = Detail.read(lines_with_errors(), errors="collect")
    seen = []
    with pytest.raises(ErrorGroup) as caught:
        for record in reader:
            seen.append(record)
    assert seen == [DETAIL, DETAIL]
    assert reader.records == [DETAIL, DETAIL]
    group = caught.value
    assert str(group) == "2 lines could not be read (2 sub-exceptions)"
    assert group.exceptions == tuple(reader.errors)
    assert [e.line_no for e in group.exceptions] == [2, 4]
    with pytest.raises(StopIteration):  # raised once; then the reader is done
        next(reader)


def test_collect_stopped_early_raises_nothing() -> None:
    # §7: no ErrorGroup unless the input is exhausted; what was found stays readable.
    with Detail.read(lines_with_errors(), errors="collect") as reader:
        for _record in reader:
            if reader.errors:
                break
    assert reader.records == [DETAIL, DETAIL]
    assert [e.line_no for e in reader.errors] == [2, 4]
    with pytest.raises(StopIteration):  # closed by the with block: nothing is raised
        next(reader)


@pytest.mark.parametrize("mode", ["raise", "skip", "collect"])
def test_errors_and_records_always_exist(mode: OnError) -> None:
    reader = Detail.read([DETAIL_LINE], errors=mode)
    assert reader.errors == [] and reader.records == []
    assert list(reader) == [DETAIL]
    assert reader.records == ([DETAIL] if mode == "collect" else [])


def test_collect_without_errors_just_ends() -> None:
    reader = Detail.read([DETAIL_LINE], errors="collect")
    assert list(reader) == [DETAIL]
    assert reader.records == [DETAIL]


def test_collect_one_error_message() -> None:
    with pytest.raises(ErrorGroup, match=r"^1 line could not be read"):
        list(Detail.read([BAD_AMOUNT], errors="collect"))


def test_error_group_is_caught_as_either_kind() -> None:
    def read_all() -> None:
        list(Detail.read(lines_with_errors(), errors="collect"))

    with pytest.raises(PunchcardError):
        read_all()

    caught: list[ParseError] = []
    try:
        read_all()
    except* ParseError as group:
        assert isinstance(group, ErrorGroup)
        caught.extend(group.exceptions)
    assert len(caught) == 2


def test_splitting_keeps_it_an_error_group() -> None:
    with pytest.raises(ErrorGroup) as caught:
        list(Detail.read(lines_with_errors(), errors="collect"))
    amounts, rest = caught.value.split(lambda e: isinstance(e, ParseError) and e.field == "amount")
    assert isinstance(amounts, ErrorGroup) and isinstance(rest, ErrorGroup)
    assert [e.field for e in amounts.exceptions] == ["amount"]
    assert [e.field for e in rest.exceptions] == ["effective"]
    assert amounts.message == caught.value.message


def test_error_group_survives_pickling() -> None:
    with pytest.raises(ErrorGroup) as caught:
        list(Detail.read(lines_with_errors(), errors="collect"))
    copy = pickle.loads(pickle.dumps(caught.value))
    assert isinstance(copy, ErrorGroup)
    assert [str(e) for e in copy.exceptions] == [str(e) for e in caught.value.exceptions]


def test_post_init_value_errors_are_skippable() -> None:
    reader = Checked.read(["1\n", "2\n", "3\n"], errors="skip")
    assert list(reader) == [Checked(1), Checked(3)]
    assert [str(e) for e in reader.errors] == [
        "line 2: Checked rejected the values: two is not allowed"
    ]


def test_other_exceptions_propagate_whatever_the_mode() -> None:
    with pytest.raises(TypeError, match="expected lines of text"):
        list(Detail.read([b"bytes"], errors="skip"))  # type: ignore[list-item]


def test_delimited_skip_and_collect() -> None:
    text = [
        "id|name|signup|E-Mail\n",
        "1|Ann|01/05/2026|\n",
        '"bad"x|y\n',
        "2|Bob|bad|\n",
        "3|Cy|03/07/2026|\n",
        '4|"open\n',
    ]
    reader = Customer.read(text, errors="skip")
    assert [c.id for c in reader] == [1, 3]
    assert [str(e) for e in reader.errors] == [
        "line 3: malformed line: '|' expected after '\"'",
        "line 4, field 'signup' (column 3): could not parse 'bad' as date: "
        "expected format '%m/%d/%Y'",
        "line 6: malformed line: unexpected end of data",
    ]


@pytest.mark.parametrize("mode", ["skip", "collect"])
def test_a_bad_header_is_raised_whatever_the_mode(mode: OnError) -> None:
    with pytest.raises(ParseError, match=r"^line 1: unexpected column 'x' in the header$"):
        list(Customer.read(["x|id|name|signup\n", "1|Ann|01/05/2026|\n"], errors=mode))
    with pytest.raises(ParseError, match=r"^line 1: malformed line"):
        list(Customer.read(['"id"x|name\n'], errors=mode))


# -- snapshots of the new messages --------------------------------------------------------


def test_str_multirecord_unknown_type() -> None:
    with pytest.raises(ParseError) as caught:
        list(ach().read([detail_line(record_type="7")]))
    assert str(caught.value) == (
        "line 1: unknown record type '7' in cols 1-1; expected one of '1', '5', '6', '8', '9'"
    )


def test_str_signed_and_choice_errors() -> None:
    class Rec(Record, layout=Fixed()):
        n: Annotated[int, Field(1, 4, signed="trailing")]
        flag: Annotated[bool, Field(5, 5)]

    with pytest.raises(ParseError) as caught:
        Rec.parse("-12Y", line_no=3)
    assert str(caught.value) == "line 3, field 'n' (cols 1-4): could not parse '-12Y' as int"
    with pytest.raises(ParseError) as caught:
        Rec.parse(" 12-?", line_no=4)
    assert str(caught.value) == (
        "line 4, field 'flag' (cols 5-5): could not parse '?' as bool: expected one of "
        "'Y', '1', 'T', 'TRUE', 'N', '0', 'F', 'FALSE' (any case)"
    )
