"""Record classes shared by several test modules."""

import enum
from datetime import date, datetime, time
from decimal import Decimal
from typing import Annotated, Literal

from punchcard import Delimited, Field, Fixed, MultiRecord, Record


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


# -- every milestone 3 type --------------------------------------------------------------


class Color(enum.StrEnum):
    RED = "R"
    GREEN = "G"


class Level(enum.IntEnum):
    LOW = 1
    HIGH = 42
    BELOW = -7


class Gauge(Record, layout=Fixed()):
    """Fixed-width: signs (each style), float, bool, enums, Literal, datetime, time."""

    lead: Annotated[int, Field(1, 8, signed="leading", pad="0")]
    trail: Annotated[Decimal, Field(9, 18, signed="trailing", implied_decimals=2)]
    punch: Annotated[Decimal | None, Field(19, 28, signed="overpunch", implied_decimals=3, pad="0")]
    ratio: Annotated[float, Field(29, 52, signed="leading")]
    flag: Annotated[bool, Field(53, 53)]
    maybe_flag: Annotated[bool | None, Field(54, 54)]
    color: Annotated[Color, Field(55, 55)]
    level: Annotated[Level, Field(56, 58, pad="0", signed="minus")]
    code: Annotated[Literal["A", "BB"], Field(59, 60)]
    when: Annotated[datetime, Field(61, 74, fmt="%Y%m%d%H%M%S")]
    at: Annotated[time | None, Field(75, 89)]


class Choice(enum.Enum):
    """str values that need quoting in a CSV."""

    PLAIN = "plain"
    COMMA = "a,b"
    QUOTE = 'say "hi"'


class Gadget(Record, layout=Delimited()):
    """Delimited: the same types, unbounded widths, offsets and quoting."""

    amount: Annotated[Decimal, Field(signed="leading")]
    ratio: Annotated[float, Field(signed="trailing")]
    count: Annotated[int | None, Field(signed="overpunch")]
    flag: Annotated[bool, Field(true_values=("yes", "y"), false_values=("no", "n"))]
    choice: Choice
    num: Literal[7, 42]
    when: datetime
    at: time | None
    delta: Annotated[Decimal, Field(signed="minus")]


# -- a NACHA-style ACH file (tests/fixtures/ach.txt) ---------------------------------------

type ServiceClass = Literal[200, 220, 225]


class SecCode(enum.StrEnum):
    PPD = "PPD"
    CCD = "CCD"
    WEB = "WEB"


class TransactionCode(enum.IntEnum):
    CHECKING_CREDIT = 22
    CHECKING_DEBIT = 27
    SAVINGS_CREDIT = 32
    SAVINGS_DEBIT = 37


ACH = Fixed(length=94)


class FileHeader(Record, layout=ACH, kw_only=True):
    record_type: Annotated[str, Field(1, 1, const=True)] = "1"
    priority: Annotated[int, Field(2, 3, pad="0", const=True)] = 1
    destination: Annotated[str, Field(4, 13, align="right")]
    origin: Annotated[str, Field(14, 23, align="right")]
    created_on: Annotated[date, Field(24, 29, fmt="%y%m%d")]
    created_at: Annotated[time, Field(30, 33, fmt="%H%M")]
    modifier: Annotated[str, Field(34, 34)] = "A"
    record_size: Annotated[int, Field(35, 37, pad="0", const=True)] = 94
    blocking_factor: Annotated[int, Field(38, 39, const=True)] = 10
    format_code: Annotated[str, Field(40, 40, const=True)] = "1"
    destination_name: Annotated[str, Field(41, 63)]
    origin_name: Annotated[str, Field(64, 86)]
    reference: Annotated[str | None, Field(87, 94)] = None


class BatchHeader(Record, layout=ACH, kw_only=True):
    record_type: Annotated[str, Field(1, 1, const=True)] = "5"
    service_class: Annotated[ServiceClass, Field(2, 4)]
    company_name: Annotated[str, Field(5, 20)]
    discretionary: Annotated[str | None, Field(21, 40)] = None
    company_id: Annotated[str, Field(41, 50)]
    sec_code: Annotated[SecCode, Field(51, 53)]
    description: Annotated[str, Field(54, 63)]
    descriptive_date: Annotated[str | None, Field(64, 69)] = None
    effective: Annotated[date, Field(70, 75, fmt="%y%m%d")]
    settlement: Annotated[str | None, Field(76, 78)] = None
    originator_status: Annotated[str, Field(79, 79, const=True)] = "1"
    odfi: Annotated[str, Field(80, 87)]
    batch_number: Annotated[int, Field(88, 94, pad="0")]


class Entry(Record, layout=ACH, kw_only=True):
    record_type: Annotated[str, Field(1, 1, const=True)] = "6"
    transaction_code: Annotated[TransactionCode, Field(2, 3)]
    routing: Annotated[str, Field(4, 11)]
    check_digit: Annotated[int, Field(12, 12)]
    account: Annotated[str, Field(13, 29)]
    amount: Annotated[Decimal, Field(30, 39, implied_decimals=2, pad="0")]
    individual_id: Annotated[str, Field(40, 54)]
    name: Annotated[str, Field(55, 76)]
    discretionary: Annotated[str | None, Field(77, 78)] = None
    addenda: Annotated[bool, Field(79, 79, true_values=("1",), false_values=("0",))] = False
    trace: Annotated[str, Field(80, 94)]


class BatchControl(Record, layout=ACH, kw_only=True):
    record_type: Annotated[str, Field(1, 1, const=True)] = "8"
    service_class: Annotated[ServiceClass, Field(2, 4)]
    entry_count: Annotated[int, Field(5, 10, pad="0")]
    entry_hash: Annotated[int, Field(11, 20, pad="0")]
    total_debit: Annotated[Decimal, Field(21, 32, implied_decimals=2, pad="0")]
    total_credit: Annotated[Decimal, Field(33, 44, implied_decimals=2, pad="0")]
    company_id: Annotated[str, Field(45, 54)]
    mac: Annotated[str | None, Field(55, 73)] = None
    odfi: Annotated[str, Field(80, 87)]
    batch_number: Annotated[int, Field(88, 94, pad="0")]


class FileControl(Record, layout=ACH, kw_only=True):
    record_type: Annotated[str, Field(1, 1, const=True)] = "9"
    batch_count: Annotated[int, Field(2, 7, pad="0")]
    block_count: Annotated[int, Field(8, 13, pad="0")]
    entry_count: Annotated[int, Field(14, 21, pad="0")]
    entry_hash: Annotated[int, Field(22, 31, pad="0")]
    total_debit: Annotated[Decimal, Field(32, 43, implied_decimals=2, pad="0")]
    total_credit: Annotated[Decimal, Field(44, 55, implied_decimals=2, pad="0")]


type AchRecord = FileHeader | BatchHeader | Entry | BatchControl | FileControl

ACH_TYPES: dict[str, type[AchRecord]] = {
    "1": FileHeader,
    "5": BatchHeader,
    "6": Entry,
    "8": BatchControl,
    "9": FileControl,
}


def ach(on_unknown: Literal["error", "skip", "raw"] = "error") -> MultiRecord[AchRecord]:
    return MultiRecord(Field(1, 1), ACH_TYPES, on_unknown)


ACH_RECORDS: list[AchRecord] = [
    FileHeader(
        destination="091000019",
        origin="123456789",
        created_on=date(2026, 12, 6),
        created_at=time(9, 30),
        destination_name="FIRST BANK",
        origin_name="ACME CORP",
        reference="REF00001",
    ),
    BatchHeader(
        service_class=200,
        company_name="ACME CORP",
        company_id="1123456789",
        sec_code=SecCode.PPD,
        description="PAYROLL",
        descriptive_date="DEC 06",
        effective=date(2026, 12, 7),
        odfi="09100001",
        batch_number=1,
    ),
    Entry(
        transaction_code=TransactionCode.CHECKING_CREDIT,
        routing="09100001",
        check_digit=9,
        account="12345678",
        amount=Decimal("1500.00"),
        individual_id="EMP001",
        name="JANE DOE",
        addenda=True,
        trace="091000010000001",
    ),
    # line 4 is an addenda ("7") record, which these types don't cover
    Entry(
        transaction_code=TransactionCode.CHECKING_DEBIT,
        routing="02100002",
        check_digit=1,
        account="987654321",
        amount=Decimal("125.00"),
        individual_id="FEE",
        name="ACME CORP",
        discretionary="S1",
        trace="091000010000002",
    ),
    BatchControl(
        service_class=200,
        entry_count=3,
        entry_hash=11200003,
        total_debit=Decimal("125.00"),
        total_credit=Decimal("1500.00"),
        company_id="1123456789",
        odfi="09100001",
        batch_number=1,
    ),
    FileControl(
        batch_count=1,
        block_count=1,
        entry_count=3,
        entry_hash=11200003,
        total_debit=Decimal("125.00"),
        total_credit=Decimal("1500.00"),
    ),
]
