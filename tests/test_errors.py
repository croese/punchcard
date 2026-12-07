"""Error hierarchy, attributes, and snapshot tests of ``str(error)``."""

import pickle
from dataclasses import replace
from decimal import Decimal

import pytest

from models import DETAIL, Customer, Detail, detail_line
from punchcard import FormatError, ParseError, PunchcardError, SchemaError


def parse_error(line: str, line_no: int | None = None) -> ParseError:
    with pytest.raises(ParseError) as caught:
        Detail.parse(line, line_no=line_no)
    return caught.value


def test_hierarchy() -> None:
    for kind in (SchemaError, ParseError, FormatError):
        assert issubclass(kind, PunchcardError)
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
    assert error.reason == "negative value -1 in an unsigned field"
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
