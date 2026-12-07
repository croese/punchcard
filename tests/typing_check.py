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

from models import DETAIL, Account, Customer, Detail
from punchcard import Field, Fixed, Record, RecordReader, Schema, schema_of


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
