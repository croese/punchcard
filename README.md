<p align="center"><img src="https://raw.githubusercontent.com/croese/punchcard/main/logo/punchcard-logo.svg" alt="punchcard" width="480"></p>

<p align="center">
  <a href="https://github.com/croese/punchcard/actions/workflows/ci.yml"><img src="https://github.com/croese/punchcard/actions/workflows/ci.yml/badge.svg?branch=main" alt="CI"></a>
  <a href="https://pypi.org/project/pypunchcard/"><img src="https://img.shields.io/pypi/v/pypunchcard" alt="PyPI version"></a>
  <a href="https://pypi.org/project/pypunchcard/"><img src="https://img.shields.io/pypi/pyversions/pypunchcard" alt="Python versions"></a>
  <a href="https://github.com/croese/punchcard/blob/main/LICENSE"><img src="https://img.shields.io/pypi/l/pypunchcard" alt="License: MIT"></a>
  <a href="https://mypy-lang.org/"><img src="https://img.shields.io/badge/mypy-strict-blue" alt="Checked with mypy --strict"></a>
  <a href="https://github.com/astral-sh/ruff"><img src="https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json" alt="Ruff"></a>
</p>

# punchcard

Read and write **fixed-width** and **delimited** (CSV, TSV, pipe, ...) files as typed
Python dataclasses. One class describes a record, and the same class parses a line and
formats it back exactly.

- **Specs translate directly.** Fixed-width columns are 1-based and inclusive, so
  "columns 30–39" in a bank's PDF is `Field(30, 39)`.
- **Typed both ways:** `str`, `int`, `Decimal` (with implied decimals), `float`,
  `bool`, dates and times, enums, `Literal`, signed numbers, mainframe overpunch, and
  your own converters.
- **Files that mix record types** (header, detail, trailer) with `MultiRecord`.
- **Never silently wrong.** Nothing is truncated or rounded, mistakes in a record
  class are caught when it's defined, and every error names the line, field and
  columns.
- **Streaming:** files of any size are read one line at a time.
- **No dependencies.** Python 3.12+, fully typed (`mypy --strict`).

```sh
pip install pypunchcard
```

The package is installed as `pypunchcard` and imported as `punchcard`. It is not
related to the `punchcards` project on PyPI.

## Example: a NACHA payroll batch

ACH payment files are fixed-width, 94 characters a line, with a different record type
on each line. Here is a simplified batch: a header, the payments, and a control
record with totals. Each field comes straight from the column ranges of the
published layout:

```python
from datetime import date
from decimal import Decimal
from enum import IntEnum
from typing import Annotated

from punchcard import Field, Fixed, MultiRecord, Record

ACH = Fixed(length=94)


class TransactionCode(IntEnum):
    CHECKING_CREDIT = 22
    CHECKING_DEBIT = 27


class BatchHeader(Record, layout=ACH, kw_only=True):
    record_type: Annotated[str, Field(1, 1, const=True)] = "5"
    service_class: Annotated[int, Field(2, 4)] = 200
    company_name: Annotated[str, Field(5, 20)]
    company_id: Annotated[str, Field(41, 50)]
    sec_code: Annotated[str, Field(51, 53)] = "PPD"
    description: Annotated[str, Field(54, 63)]
    effective: Annotated[date, Field(70, 75, fmt="%y%m%d")]
    batch_number: Annotated[int, Field(88, 94, pad="0")]


class Entry(Record, layout=ACH, kw_only=True):
    record_type: Annotated[str, Field(1, 1, const=True)] = "6"
    transaction_code: Annotated[TransactionCode, Field(2, 3)]
    routing: Annotated[str, Field(4, 12)]
    account: Annotated[str, Field(13, 29)]
    amount: Annotated[Decimal, Field(30, 39, implied_decimals=2, pad="0")]
    individual_id: Annotated[str, Field(40, 54)]
    name: Annotated[str, Field(55, 76)]
    addenda: Annotated[bool, Field(79, 79, true_values=("1",), false_values=("0",))] = False
    trace: Annotated[str, Field(80, 94)]


class BatchControl(Record, layout=ACH, kw_only=True):
    record_type: Annotated[str, Field(1, 1, const=True)] = "8"
    service_class: Annotated[int, Field(2, 4)] = 200
    entry_count: Annotated[int, Field(5, 10, pad="0")]
    total_debit: Annotated[Decimal, Field(21, 32, implied_decimals=2, pad="0")]
    total_credit: Annotated[Decimal, Field(33, 44, implied_decimals=2, pad="0")]
    company_id: Annotated[str, Field(45, 54)]
    batch_number: Annotated[int, Field(88, 94, pad="0")]


ach = MultiRecord[BatchHeader | Entry | BatchControl](
    discriminator=Field(1, 1),
    types={"5": BatchHeader, "6": Entry, "8": BatchControl},
)
```

`const=True` pins a field to its default, `implied_decimals=2` stores cents without a
decimal point, `pad="0"` zero-fills numbers, and columns no field covers are written
as spaces. `MultiRecord` picks the class for each line from its first column.

Write a batch:

```python
batch = [
    BatchHeader(
        company_name="ACME CORP",
        company_id="1123456789",
        description="PAYROLL",
        effective=date(2026, 12, 7),
        batch_number=1,
    ),
    Entry(
        transaction_code=TransactionCode.CHECKING_CREDIT,
        routing="091000019",
        account="12345678",
        amount=Decimal("1500.00"),
        individual_id="EMP001",
        name="JANE DOE",
        trace="091000010000001",
    ),
    Entry(
        transaction_code=TransactionCode.CHECKING_CREDIT,
        routing="021000021",
        account="987654321",
        amount=Decimal("2250.75"),
        individual_id="EMP002",
        name="JOHN ROE",
        trace="091000010000002",
    ),
    BatchControl(
        entry_count=2,
        total_debit=Decimal(0),
        total_credit=Decimal("3750.75"),
        company_id="1123456789",
        batch_number=1,
    ),
]
ach.write("payroll.ach", batch)
```

```text
5200ACME CORP                           1123456789PPDPAYROLL         261207            0000001
62209100001912345678         0000150000EMP001         JANE DOE                0091000010000001
622021000021987654321        0000225075EMP002         JOHN ROE                0091000010000002
8200000002          0000000000000000003750751123456789                                 0000001
```

Read it back, with each line parsed by its own class, and check the totals:

```python
credits = Decimal(0)
for record in ach.read("payroll.ach"):
    match record:
        case Entry(transaction_code=TransactionCode.CHECKING_CREDIT, amount=amount):
            credits += amount
        case BatchControl(total_credit=expected):
            assert credits == expected == Decimal("3750.75")
```

A bad line fails with its line number, field and columns:

```python
from punchcard import ParseError

try:
    Entry.parse("622091000019" + "12345678".ljust(17) + "00001500X0" + " " * 55, line_no=2)
except ParseError as error:
    assert str(error) == (
        "line 2, field 'amount' (cols 30-39): could not parse '00001500X0' as Decimal"
    )
```

## Delimited files

Delimited records work the same way, with columns in field order:

```python
from punchcard import Delimited


class Employee(Record, layout=Delimited(header=True)):
    id: int
    name: str
    salary: Decimal
    email: Annotated[str | None, Field(column="E-Mail")] = None


Employee.write("staff.csv", [Employee(1, "Jane Doe", Decimal("85000.00"))])
assert list(Employee.read("staff.csv")) == [Employee(1, "Jane Doe", Decimal("85000.00"))]
```

## Documentation

- [punchcard by example](https://github.com/croese/punchcard/blob/main/docs/example.md):
  a guided tour of every feature, including skipping bad lines, custom converters
  and using records with Pydantic.
- [Reference](https://github.com/croese/punchcard/blob/main/docs/reference.md): every
  option, with its default.
- [Design](https://github.com/croese/punchcard/blob/main/docs/design.md): the
  decisions behind punchcard, and ideas for later versions.

## License

MIT
