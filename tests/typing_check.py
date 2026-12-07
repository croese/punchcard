"""Static typing checks, verified by ``uv run mypy`` (not collected by pytest).

The functions are never called. mypy checks that each ``assert_type`` holds, and,
because strict mode turns on ``warn_unused_ignores``, that every
``# type: ignore[...]`` below silences a real error. Those lines prove that type
checkers see the ``__init__`` that `Record` generates (PEP 681).
"""

import dataclasses
from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from typing import Annotated, assert_type

from models import ACH_RECORDS, DETAIL, Account, Customer, Detail, Entry, FileHeader
from punchcard import (
    Converter,
    ErrorGroup,
    Field,
    Fixed,
    MultiRecord,
    ParseError,
    RawLine,
    Record,
    RecordReader,
    Schema,
    schema_of,
)


def read_is_typed() -> None:
    rows = Detail.read("payments.txt")
    assert_type(rows, RecordReader[Detail])
    as_iterator: Iterator[Detail] = Detail.read("payments.txt")
    assert_type(next(as_iterator), Detail)
    for row in Detail.read("payments.txt"):
        assert_type(row, Detail)
    with Detail.read("payments.txt") as managed:
        assert_type(managed, RecordReader[Detail])


def parse_format_write_are_typed() -> None:
    assert_type(Detail.parse("6..."), Detail)
    assert_type(Detail.format(DETAIL), str)
    assert_type(Detail.write("out.txt", [DETAIL]), int)
    assert_type(schema_of(Detail), Schema[Detail])
    Detail.format(Account(1, "NY", None, Decimal(0), None))  # type: ignore[arg-type]


def generated_init_is_checked() -> None:
    detail = Detail(account="1", amount=Decimal(1), effective=date(2026, 1, 1), name="A")
    assert_type(detail, Detail)
    Detail(account="1", amount=Decimal(1), effective=date(2026, 1, 1))  # type: ignore[call-arg]
    Detail("6", "1", Decimal(1), date(2026, 1, 1), "A")  # type: ignore[call-arg]  # kw_only
    Detail(account="1", amount=1.5, effective=date(2026, 1, 1), name="A")  # type: ignore[arg-type]
    Account(1, "NY", None, Decimal(0), None)  # positional: Account is not kw_only


class Frozen(Record, layout=Fixed(), frozen=True):
    code: Annotated[str, Field(1, 2)]
    seen: int = dataclasses.field(default=0, init=False)
    tags: list[str] = dataclasses.field(default_factory=list, init=False)


class Sub(Detail, layout=Fixed(length=96), kw_only=True):
    extra: Annotated[str | None, Field(95, 96)] = None


def class_arguments_and_field_specifiers_are_understood() -> None:
    frozen = Frozen("ab")
    frozen.code = "cd"  # type: ignore[misc]
    Frozen("ab", seen=1)  # type: ignore[call-arg]
    assert_type(Sub.parse("..."), Sub)
    assert_type(Sub.read("in.txt"), RecordReader[Sub])


def delimited_records_are_typed() -> None:
    rows = Customer.read("c.psv")
    assert_type(rows, RecordReader[Customer])
    for row in rows:
        assert_type(row, Customer)
    assert_type(Customer.parse("1|Ann|01/05/2026|"), Customer)
    assert_type(schema_of(Customer).length, int | None)
    Customer(1, "Ann", date(2026, 1, 5))
    Customer(1, "Ann")  # type: ignore[call-arg]
    Customer("1", "Ann", date(2026, 1, 5))  # type: ignore[arg-type]


def error_modes_are_typed() -> None:
    reader = Detail.read("payments.txt", errors="collect")
    assert_type(reader.records, list[Detail])
    assert_type(reader.errors, list[ParseError])
    Detail.read("payments.txt", errors="ignore")  # type: ignore[arg-type]
    try:
        list(reader)
    except ErrorGroup as group:
        assert_type(group.exceptions, tuple[ParseError, ...])
        assert_type(group.exceptions[0].line_no, int | None)


def multirecord_is_typed() -> None:
    ach = MultiRecord[FileHeader | Entry](Field(1, 1), {"1": FileHeader, "6": Entry})
    rows = ach.read("payments.ach")
    assert_type(rows, RecordReader[FileHeader | Entry | RawLine])
    for row in rows:
        match row:
            case Entry():
                assert_type(row, Entry)
            case FileHeader():
                assert_type(row, FileHeader)
            case RawLine(line_no=line_no):
                assert_type(line_no, int)
    header = ACH_RECORDS[0]
    assert isinstance(header, FileHeader)
    assert_type(ach.write("out.ach", [header, RawLine(2, "7...")]), int)
    ach.write("out.ach", [ACH_RECORDS[1]])  # type: ignore[list-item]  # a BatchHeader
    MultiRecord[Entry](Field(1, 1), {"6": Entry}, on_unknown="keep")  # type: ignore[arg-type]
    MultiRecord(Field(1, 1), {"1": str})  # type: ignore[type-var]


class Upper:
    def parse(self, text: str) -> str:
        return text.upper()

    def format(self, value: str) -> str:
        return value.lower()


def converters_and_new_options_are_typed() -> None:
    converter: Converter[str] = Upper()
    Field(converter=converter)
    Field(signed="overpunch")
    Field(signed="minus")
    Field(signed="both")  # type: ignore[arg-type]
    Field(true_values=("J",), false_values=("N",))
