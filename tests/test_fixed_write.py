"""Formatting and writing fixed-width records."""

import io
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any

import pytest

from models import DETAIL, DETAIL_LINE, Account, Detail, detail_line
from punchcard import Field, Fixed, FormatError, Record, record


def test_format() -> None:
    assert Detail.format(DETAIL) == DETAIL_LINE


def test_format_is_always_exactly_length_characters() -> None:
    line = Detail.format(replace(DETAIL, memo="x" * 37))
    assert line == detail_line(memo="x" * 37)
    assert len(Detail.format(DETAIL)) == 94


def test_gaps_and_trailing_space_are_written_with_fill() -> None:
    @record(Fixed(length=12, fill="."))
    @dataclass
    class Gappy(Record):
        a: Annotated[str, Field(3, 4)]
        b: Annotated[str, Field(7, 8)]

    assert Gappy.format(Gappy("ab", "c")) == "..ab..c ...."


def test_format_account() -> None:
    acct = Account(7, "NY", Decimal("1234.5"), Decimal("2.75"), date(2020, 2, 29))
    assert Account.format(acct) == "000007.  NY000000123450   2.752020-02-29"
    empty = Account(7, "NY", None, Decimal(0), None)
    assert Account.format(empty) == "000007.  NY" + " " * 12 + "      0" + " " * 10


def test_const_mismatch_on_write() -> None:
    with pytest.raises(
        FormatError, match=r"field 'record_type' \(cols 1-1\): expected constant '6', got '5'"
    ):
        Detail.format(replace(DETAIL, record_type="5"))


def test_format_rejects_other_types() -> None:
    bad: Any = "not a record"
    with pytest.raises(FormatError, match=r"^expected a Detail, got str$"):
        Detail.format(bad)


def test_write_path(tmp_path: Path) -> None:
    path = tmp_path / "out.txt"
    assert Detail.write(path, [DETAIL, DETAIL]) == 2
    assert path.read_bytes() == f"{DETAIL_LINE}\n{DETAIL_LINE}\n".encode()
    assert Detail.write(str(path), iter([DETAIL])) == 1
    assert path.read_text() == f"{DETAIL_LINE}\n"


def test_write_nothing(tmp_path: Path) -> None:
    path = tmp_path / "out.txt"
    assert Detail.write(path, []) == 0
    assert path.read_bytes() == b""


@pytest.mark.parametrize("newline", ["\n", "\r\n", "\r"])
def test_write_newline(tmp_path: Path, newline: str) -> None:
    path = tmp_path / "out.txt"
    Detail.write(path, [DETAIL, DETAIL], newline=newline)
    assert path.read_bytes() == f"{DETAIL_LINE}{newline}{DETAIL_LINE}{newline}".encode()


def test_write_invalid_newline() -> None:
    with pytest.raises(ValueError, match="newline must be one of"):
        Detail.write(io.StringIO(), [DETAIL], newline="\n\n")


def test_write_encoding(tmp_path: Path) -> None:
    path = tmp_path / "out.txt"
    Detail.write(path, [replace(DETAIL, name="Zoë")], encoding="latin-1")
    assert path.read_bytes() == (detail_line(name="Zoë") + "\n").encode("latin-1")


def test_write_text_file_is_left_open() -> None:
    dest = io.StringIO()
    assert Detail.write(dest, [DETAIL]) == 1
    assert not dest.closed
    assert dest.getvalue() == DETAIL_LINE + "\n"


def test_write_error_reports_the_line_number() -> None:
    dest = io.StringIO()
    bad = replace(DETAIL, amount=Decimal("1.234"))
    with pytest.raises(
        FormatError,
        match=r"^line 2, field 'amount' \(cols 18-27\): 1.234 has more than 2 decimal places",
    ) as caught:
        Detail.write(dest, [DETAIL, bad, DETAIL])
    assert caught.value.line_no == 2
    assert dest.getvalue() == DETAIL_LINE + "\n"  # lines before the error are written


def test_write_then_read(tmp_path: Path) -> None:
    path = tmp_path / "out.txt"
    records = [DETAIL, replace(DETAIL, memo="  indented memo", amount=Decimal("0.01"))]
    Detail.write(path, records, newline="\r\n")
    assert list(Detail.read(path)) == records
