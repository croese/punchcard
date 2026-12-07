"""Record classes shared by several test modules."""

from datetime import date
from decimal import Decimal
from typing import Annotated

from punchcard import Delimited, Field, Fixed, Record


class Detail(Record, layout=Fixed(length=94), kw_only=True):
    """The §5.1 example from docs/design.md."""

    record_type: Annotated[str, Field(1, 1, const=True)] = "6"
    account: Annotated[str, Field(2, 17)]
    amount: Annotated[Decimal, Field(18, 27, implied_decimals=2, align="right", pad="0")]
    effective: Annotated[date, Field(28, 35, fmt="%Y%m%d")]
    name: Annotated[str, Field(36, 57)]
    memo: Annotated[str | None, Field(58, 94)] = None


class Account(Record, layout=Fixed(length=40, fill=".")):
    """Gaps, a non-space fill, right-aligned text, ISO dates, and Optional numbers."""

    id: Annotated[int, Field(1, 6, pad="0")]
    # column 7 is a gap
    branch: Annotated[str, Field(8, 11, align="right")]
    balance: Annotated[Decimal | None, Field(12, 23, implied_decimals=2, pad="0")]
    rate: Annotated[Decimal, Field(24, 30)]
    opened: Annotated[date | None, Field(31, 40)]


class Customer(Record, layout=Delimited(sep="|", header=True)):
    """The §5.1 Delimited example from docs/design.md."""

    id: int
    name: str
    signup: Annotated[date, Field(fmt="%m/%d/%Y")]
    email: Annotated[str | None, Field(column="E-Mail")] = None


class Ledger(Record, layout=Delimited()):
    """Plain CSV with every Milestone 1 type, Optional fields and default options."""

    ref: str
    qty: int
    amount: Decimal
    cents: Annotated[Decimal, Field(implied_decimals=2)]
    posted: date
    memo: str | None = None
    batch: int | None = None


def detail_line(
    *,
    record_type: str = "6",
    account: str = "1234567890",
    amount: str = "0000012345",
    effective: str = "20261206",
    name: str = "Jane Doe",
    memo: str = "",
) -> str:
    """Build a 94-character `Detail` line from raw column text."""
    line = (
        record_type
        + account.ljust(16)
        + amount.rjust(10, "0")
        + effective
        + name.ljust(22)
        + memo.ljust(37)
    )
    assert len(line) == 94, len(line)
    return line


DETAIL = Detail(
    account="1234567890",
    amount=Decimal("123.45"),
    effective=date(2026, 12, 6),
    name="Jane Doe",
)
DETAIL_LINE = detail_line()
