# punchcard by example

A worked example of what punchcard does. It follows one fixed-width payments file
from definition to reading, writing and error handling, then a pipe-delimited
customer file with a header row. Along the way it covers every built-in type,
signed numbers, custom converters, skipping bad lines, files that mix record types,
and using records with Pydantic. Every option is listed in the [reference](reference.md).

Every code block on this page runs, in order, as part of the test suite
(`tests/test_docs.py`). If the library changes and an example stops being true,
the tests fail.

## Contents

**Fixed-width: a payments file**

1. [Describe the record](#1-describe-the-record)
2. [Format and parse one line](#2-format-and-parse-one-line)
3. [Write a file, read it back](#3-write-a-file-read-it-back)
4. [Blank fields and `None`](#4-blank-fields-and-none)
5. [Errors tell you exactly where](#5-errors-tell-you-exactly-where)
6. [Inspect the layout](#6-inspect-the-layout)
7. [Mistakes are caught at definition time](#7-mistakes-are-caught-at-definition-time)
8. [Text round-trip limits](#8-text-round-trip-limits)

**Delimited: a customer file**

9. [Delimited files](#9-delimited-files): [Headers](#headers), [Errors](#errors),
   [Layout options](#layout-options)

**Beyond text and numbers**

10. [More types](#10-more-types)
11. [Signed numbers](#11-signed-numbers)
12. [Custom converters](#12-custom-converters)
13. [Bad lines: skip or collect](#13-bad-lines-skip-or-collect)
14. [Files with several record types](#14-files-with-several-record-types)
15. [Using with Pydantic](#15-using-with-pydantic)

**Reference**

16. [Types](#16-types)
- [Where next](#where-next)

## 1. Describe the record

A vendor spec says the payments file has 60-character lines:

| Columns | Field | Notes |
|---|---|---|
| 1 | Record type | always `6` |
| 2–11 | Account | text |
| 12–21 | Amount | cents, zero-padded: `0000125000` is 1,250.00 |
| 22–29 | Payment date | `YYYYMMDD` |
| 30–31 | Filler | |
| 32–51 | Payee name | text |
| 52–60 | Memo | optional text |

Each column range goes straight into a `Field`. Positions are 1-based and inclusive,
as the spec writes them:

```python
from datetime import date
from decimal import Decimal
from typing import Annotated

from punchcard import Field, Fixed, Record


class Payment(Record, layout=Fixed(length=60), kw_only=True):
    record_type: Annotated[str, Field(1, 1, const=True)] = "6"
    account: Annotated[str, Field(2, 11)]
    amount: Annotated[Decimal, Field(12, 21, implied_decimals=2, pad="0")]
    paid_on: Annotated[date, Field(22, 29, fmt="%Y%m%d")]
    name: Annotated[str, Field(32, 51)]
    memo: Annotated[str | None, Field(52, 60)] = None
```

Here is what each part does:

- `Record` makes the class a dataclass, so you get `__init__`, `==` and a readable
  `repr`. Type checkers see the generated `__init__` too.
- `layout=` is required. Every other class argument goes to `dataclasses.dataclass`.
  Here, `kw_only=True` lets the defaulted `record_type` come first, in column order.
  (`slots=True` is not supported.)
- `const=True` means the value must equal the default, `"6"`, both on read and on
  write.
- `implied_decimals=2` means the field holds cents with no decimal point.
  `pad="0"` zero-fills it on the left, since numbers are right-aligned by default.
- `str | None` makes a field optional: a blank field reads as `None`.

The class is checked as soon as it's defined. Overlapping columns, a field past
column 60, an unsupported type and other mistakes raise `SchemaError`
[right away](#7-mistakes-are-caught-at-definition-time).

## 2. Format and parse one line

```python
payment = Payment(
    account="1234567890",
    amount=Decimal("1250.00"),
    paid_on=date(2026, 12, 6),
    name="Acme Payroll",
)

line = Payment.format(payment)
assert line == "61234567890000012500020261206  Acme Payroll        " + " " * 9
assert len(line) == 60

assert Payment.parse(line) == payment
```

Text is left-aligned and numbers are right-aligned. The filler columns 30–31 are
written with the layout's `fill` character, a space by default (shown here as the
two characters after `20261206`).

Nothing is ever truncated. A value that doesn't fit raises `FormatError` (see
[section 5](#5-errors-tell-you-exactly-where)).

## 3. Write a file, read it back

`write` takes any iterable of records and returns how many it wrote:

```python
payments = [
    payment,
    Payment(
        account="987654321",
        amount=Decimal("0.99"),
        paid_on=date(2026, 12, 7),
        name="Globex",
        memo="Refund",
    ),
]

count = Payment.write("payments.txt", payments)
assert count == 2
```

`read` is lazy. It reads and parses one line at a time, so a multi-gigabyte file
uses constant memory. Use it in a `with` block to close the file even if you stop
early:

```python
with Payment.read("payments.txt") as rows:
    first = next(rows)

assert first == payment

total = sum(p.amount for p in Payment.read("payments.txt"))
assert total == Decimal("1250.99")
```

`read` accepts a path, an open text file, or any iterable of lines. punchcard only
closes files it opened itself. A few details to know:

- `\n`, `\r\n` and `\r` line endings all work.
- Empty lines are skipped. Pass `skip_blank=False` to keep them.
- The default encoding, `utf-8-sig`, ignores the byte-order mark that Windows tools
  often add. `write` writes plain UTF-8.
- Lines shorter than 60 characters are padded with spaces, since many tools trim
  trailing blanks. `Fixed(on_short="error")` rejects them instead.

```python
lines = [
    "\n",  # empty: skipped
    line.rstrip() + "\r\n",  # trailing blanks trimmed: still fine
]
assert list(Payment.read(lines)) == [payment]
```

## 4. Blank fields and `None`

- **Optional fields** (`T | None`): a blank field reads as `None`, and `None` is
  written as spaces.
- **Required text**: a blank field reads as `""`. Blank text is ordinary data.
- **Other required fields** (numbers, dates): a blank field takes the dataclass
  default, if there is one. Otherwise it's a `ParseError`.

```python
assert Payment.parse(line).memo is None  # columns 52-60 are blank

blank_name = line[:31] + " " * 20 + line[51:]
assert Payment.parse(blank_name).name == ""
```

Zero-padded numbers keep their zeros, so `0000000000` is `Decimal("0.00")`, not
blank. To write `None` into such a field, punchcard uses spaces, because an
all-zero field would read back as zero.

## 5. Errors tell you exactly where

A bad line raises `ParseError`. Its message names the line, the field and its
columns, and shows the raw text:

```python
from punchcard import FormatError, ParseError

bad = line[:11] + "00012A4567" + line[21:]
try:
    Payment.parse(bad, line_no=1043)
except ParseError as error:
    assert str(error) == (
        "line 1043, field 'amount' (cols 12-21): could not parse '00012A4567' as Decimal"
    )
    assert error.field == "amount"
    assert error.columns == (12, 21)
    assert error.raw == "00012A4567"
else:
    raise AssertionError("expected a ParseError")
```

The same information is available as attributes: `line_no`, `field`, `columns`,
`raw`, `record_type` and `reason`. When reading a file, `line_no` is filled in for
you.

Writing raises `FormatError` instead of truncating or rounding:

```python
too_precise = Payment(account="1", amount=Decimal("1.234"), paid_on=date(2026, 12, 6), name="A")
try:
    Payment.format(too_precise)
except FormatError as error:
    assert error.reason == "1.234 has more than 2 decimal places (no rounding)"
else:
    raise AssertionError("expected a FormatError")

too_long = Payment(account="12345678901", amount=Decimal(1), paid_on=date(2026, 12, 6), name="A")
try:
    Payment.format(too_long)
except FormatError as error:
    assert error.reason == "'12345678901' is 11 characters, field width is 10"
else:
    raise AssertionError("expected a FormatError")
```

Other rules, each one a `ParseError` on read:

- Numbers accept ASCII digits only.
- Dates must match their format exactly. With `%Y%m%d`, `"2024111"` is rejected,
  not guessed.
- A `const` field must hold its value.

```python
wrong_type = "7" + line[1:]
try:
    Payment.parse(wrong_type)
except ParseError as error:
    assert error.reason == "expected constant '6', got '7'"
else:
    raise AssertionError("expected a ParseError")

lenient_date = line[:21] + "2024111 " + line[29:]
try:
    Payment.parse(lenient_date)
except ParseError as error:
    assert error.reason == "could not parse '2024111 ' as date: expected format '%Y%m%d'"
else:
    raise AssertionError("expected a ParseError")
```

Every error is a `PunchcardError`, so one `except` can catch them all.

## 6. Inspect the layout

`schema_of` shows the compiled layout. `gaps()` lists the columns no field covers,
so you can confirm the filler matches the vendor spec:

```python
from punchcard import schema_of

schema = schema_of(Payment)
assert schema.length == 60
assert schema.gaps() == [(30, 31)]
```

## 7. Mistakes are caught at definition time

A layout mistake fails when the class is defined, not when the first file is read:

```python
from punchcard import SchemaError

try:

    class Broken(Record, layout=Fixed(length=60)):
        account: Annotated[str, Field(2, 11)]
        amount: Annotated[Decimal, Field(11, 20, implied_decimals=2)]
except SchemaError as error:
    assert str(error) == "Broken: fields 'account' (2-11) and 'amount' (11-20) overlap"
else:
    raise AssertionError("expected a SchemaError")
```

These also raise `SchemaError` when the class is defined:

- a missing `layout=`
- a field past the record length
- `implied_decimals` on anything but `Decimal`
- `fmt` on a non-date field
- an unsupported type
- a field named `parse`, `format`, `read` or `write`

## 8. Text round-trip limits

For fixed-width text, only the padded side is stripped on read: trailing pad for
left-aligned fields, leading pad for right-aligned ones. Two consequences:

- Pad characters at that edge don't survive a round trip. `"ab "` in a left-aligned
  field reads back as `"ab"`. Leading spaces are kept.
- Text with a non-space pad must set `strip=False`, which keeps the raw field text.
  Otherwise stripping `"0"` from a zero-padded code would turn `"0012"` into `"12"`.

```python
class Code(Record, layout=Fixed()):
    branch: Annotated[str, Field(1, 6, align="right", pad="0", strip=False)]


assert Code.format(Code("12")) == "000012"
assert Code.parse("000012").branch == "000012"
```

## 9. Delimited files

The same classes work for CSV, TSV, pipe-delimited and similar files. Use a
`Delimited` layout. Fields need no `Field(...)`: each one's column is its position
in the class.

A CRM export looks like this:

```text
id|name|signup|E-Mail
1|Ann Lee|01/05/2026|ann@example.com
```

```python
from punchcard import Delimited


class Customer(Record, layout=Delimited(sep="|", header=True)):
    id: int
    name: str
    signup: Annotated[date, Field(fmt="%m/%d/%Y")]
    email: Annotated[str | None, Field(column="E-Mail")] = None
```

- `header=True` means the first row holds column names. Each field's header name is
  its field name unless `column=` says otherwise.
- `Field` options that describe the value (`fmt`, `implied_decimals`, `const`,
  `null_values`, `strip`) work as in fixed-width files. `start`, `end`, `align` and
  `pad` are fixed-width only.

Quoting follows the `csv` module. A value that contains the separator, a quote or a
line break is quoted; quotes inside are doubled:

```python
ann = Customer(id=1, name='Ann "Annie" Lee', signup=date(2026, 1, 5))
assert Customer.format(ann) == '1|"Ann ""Annie"" Lee"|01/05/2026|'
assert Customer.parse('1|"Ann ""Annie"" Lee"|01/05/2026|') == ann
```

An empty value in an Optional field reads as `None`, and `None` is written as an
empty value. Blank required fields follow the [rules in section 4](#4-blank-fields-and-none).

Values are stripped of surrounding whitespace, quoted ones too: `csv` removes the
quotes before punchcard sees the value. When surrounding whitespace matters, set
`strip=False`:

```python
class Label(Record, layout=Delimited()):
    trimmed: str
    exact: Annotated[str, Field(strip=False)]


assert Label.parse('" a "," a "') == Label("a", " a ")
```

### Headers

`write` puts the header first. It isn't included in the count:

```python
assert Customer.write("customers.psv", [ann]) == 1
with open("customers.psv", encoding="utf-8") as f:
    assert f.read() == 'id|name|signup|E-Mail\n1|"Ann ""Annie"" Lee"|01/05/2026|\n'
```

On read, columns are matched by header name, so they may come in any order. This is
`header_match="names"`, the default. `"exact"` requires the header to match the
class exactly; `"ignore"` skips the first row and goes by position.

```python
rows = [
    "signup|E-Mail|name|id\n",
    "12/06/2026||Dee|7\n",
]
assert list(Customer.read(rows)) == [Customer(id=7, name="Dee", signup=date(2026, 12, 6))]
```

The header is the first non-empty row. A byte-order mark at its start is removed
even when you opened the file yourself without `utf-8-sig`:

```python
import io

with_bom = io.StringIO("\ufeffid|name|signup|E-Mail\n7|Dee|12/06/2026|\n")
assert [c.id for c in Customer.read(with_bom)] == [7]
```

A missing column is an error, unless its field has a default. An unknown column is
an error too, unless you pass `extra_columns="ignore"`:

```python
try:
    list(Customer.read(["id|name|signup|E-Mail|notes\n"]))
except ParseError as error:
    assert str(error) == "line 1: unexpected column 'notes' in the header"
else:
    raise AssertionError("expected a ParseError")

try:
    list(Customer.read(["id|name\n"]))
except ParseError as error:
    assert str(error) == "line 1: the header is missing column 'signup'"
else:
    raise AssertionError("expected a ParseError")
```

`parse` and `format` work on one data line, so they always use the order of the
class.

### Errors

A delimited error names the field and its 1-based `column_index` instead of
character columns:

```python
try:
    Customer.parse("1|Ann|13/45/2026|", line_no=12)
except ParseError as error:
    assert str(error) == (
        "line 12, field 'signup' (column 3): could not parse '13/45/2026' as date: "
        "expected format '%m/%d/%Y'"
    )
    assert error.column_index == 3
else:
    raise AssertionError("expected a ParseError")
```

A quoted value may span lines. Errors then report the line where the record starts:

```python
rows = [
    "id|name|signup|E-Mail\n",
    '1|"Ann\n',
    'Lee"|01/05/2026|\n',
]
assert [c.name for c in Customer.read(rows)] == ["Ann\nLee"]

try:
    list(Customer.read(rows[:2]))  # the closing quote never comes
except ParseError as error:
    assert str(error) == "line 2: malformed line: unexpected end of data"
else:
    raise AssertionError("expected a ParseError")
```

### Layout options

| Option | Default | Meaning |
|---|---|---|
| `sep` | `","` | the separator, one character |
| `quotechar` | `'"'` | the quote character |
| `escapechar` | `None` | escapes the separator and quotes instead of doubling quotes |
| `quoting` | `"minimal"` | `"minimal"` quotes only when needed; `"all"` quotes every value; `"nonnumeric"` quotes all but numbers; `"none"` never quotes |
| `header` | `False` | whether the first row is a header |
| `header_match` | `"names"` | `"names"`, `"exact"` or `"ignore"` |
| `extra_columns` | `"error"` | `"ignore"` skips unknown columns (by header name, or past the last field) |

```python
class Sale(Record, layout=Delimited(quoting="nonnumeric")):
    sku: str
    qty: int
    price: Decimal


assert Sale.format(Sale("A-1", 3, Decimal("9.50"))) == '"A-1",3,9.50'
```

With `quoting="none"` and no `escapechar`, a value that contains the separator, the
quote character or a line break can't be written, so `format` raises `FormatError`
rather than write a broken line. A column name like that can't go in the header,
so with `header=True` it's a `SchemaError` when the class is defined:

```python
try:

    class Export(Record, layout=Delimited(quoting="none", header=True)):
        total: Annotated[int, Field(column="Total, USD")]
except SchemaError as error:
    assert str(error) == (
        "Export.total: column 'Total, USD' contains ',', which quoting='none' can't "
        "write in the header without an escapechar"
    )
else:
    raise AssertionError("expected a SchemaError")
```

## 10. More types

Besides `str`, `int`, `Decimal` and `date`, fields can be `bool`, `float`, `datetime`,
`time`, an `Enum`, or a `Literal`:

```python
import enum
from datetime import datetime, time
from typing import Literal


class Status(enum.StrEnum):
    ACTIVE = "A"
    CLOSED = "C"


class Account(Record, layout=Delimited()):
    number: str
    status: Status
    tier: Literal[1, 2, 3]
    overdraft: bool
    rate: float
    opened: datetime
    cutoff: Annotated[time, Field(fmt="%H%M")]


account = Account("ACC-1", Status.ACTIVE, 2, False, 0.035, datetime(2026, 12, 6, 9, 30), time(17))
account_line = Account.format(account)
assert account_line == "ACC-1,A,2,N,0.035,2026-12-06T09:30:00,1700"
assert Account.parse(account_line) == account
```

- **`bool`** reads any of `true_values` (`Y`, `1`, `T`, `TRUE`) or `false_values`
  (`N`, `0`, `F`, `FALSE`), in any case, and writes the first of each. Set your own
  with `Field(true_values=("yes",), false_values=("no",))`.
- **`float`** reads plain decimal text and writes the shortest text that reads back
  as the same float, never with an exponent: `1e-7` is written as `0.0000001`. An
  `int` value is written as a float (`3.0`). For money, use `Decimal`.
- **An `Enum`** is read and written by its value. The values must be all `str` or all
  `int`.
- **A `Literal`** must be one of its values, also all `str` or all `int`. Enums and
  `Literal`s with `int` values behave like numbers: right-aligned in fixed-width files,
  they can be zero-padded, and they take `signed=` ([section 11](#11-signed-numbers)).
  One with a negative value needs it.
- **`datetime` and `time`** use ISO 8601 by default (`2026-12-06T09:30:00`, `17:00:00`),
  or `fmt`. Like dates, they must match exactly. Without `fmt`,
  `"2026-12-06 09:30:00"` (a space instead of `T`) is rejected rather than guessed.

```python
try:
    Account.parse("ACC-1,A,2,maybe,0.035,2026-12-06T09:30:00,1700")
except ParseError as error:
    assert error.reason == (
        "could not parse 'maybe' as bool: expected one of "
        "'Y', '1', 'T', 'TRUE', 'N', '0', 'F', 'FALSE' (any case)"
    )
else:
    raise AssertionError("expected a ParseError")
```

## 11. Signed numbers

Numbers are unsigned unless you say otherwise. A sign on read is a `ParseError`, and
a negative value on write is a `FormatError`:

```python
from dataclasses import replace

try:
    Payment.format(replace(payment, amount=Decimal("-1.00")))
except FormatError as error:
    assert error.reason == (
        'negative value -1.00 in an unsigned field (set signed="minus" to allow it)'
    )
else:
    raise AssertionError("expected a FormatError")
```

`signed=` adds a sign to an `int`, `Decimal` or `float` field:

- `"minus"`: a `-` before negative numbers only, the usual style in CSV files.
  Positive numbers have no sign, and a `+` on read is a `ParseError`, so every line
  writes back exactly as it was read.
- `"leading"` and `"trailing"`: a `+` or `-` before or after the digits. It counts
  toward the field width.
- `"overpunch"`: the last digit carries the sign, as in mainframe zoned decimals.
  `{` and `A`–`I` are +0 to +9; `}` and `J`–`R` are −0 to −9.

```python
class Adjustment(Record, layout=Fixed()):
    delta: Annotated[int, Field(1, 6, signed="leading", pad="0")]
    fee: Annotated[Decimal, Field(7, 12, signed="trailing", implied_decimals=2)]
    balance: Annotated[Decimal, Field(13, 20, signed="overpunch", implied_decimals=2, pad="0")]


adjustment = Adjustment(delta=-42, fee=Decimal("1.50"), balance=Decimal("-1234.56"))
assert Adjustment.format(adjustment) == "-00042  150+0012345O"
assert Adjustment.parse("-00042  150+0012345O") == adjustment
```

Writing always emits the sign, `+` included. Zero padding goes between a leading
sign and the digits (`-00042`). Reading also accepts plain digits as positive:

```python
assert Adjustment.parse("000042   1500012345{") == Adjustment(
    delta=42, fee=Decimal("1.50"), balance=Decimal("1234.50")
)
```

With `"minus"` only negative numbers get a sign. Zero padding still goes after it:

```python
class Transfer(Record, layout=Delimited()):
    amount: Annotated[Decimal, Field(signed="minus")]
    days: Annotated[int, Field(signed="minus")]


assert Transfer.format(Transfer(Decimal("-12.50"), 3)) == "-12.50,3"
assert Transfer.parse("-12.50,3") == Transfer(Decimal("-12.50"), 3)


class Ledger(Record, layout=Fixed()):
    change: Annotated[int, Field(1, 8, signed="minus", pad="0")]


assert Ledger.format(Ledger(-1234)) == "-0001234"
assert Ledger.format(Ledger(1234)) == "00001234"
```

## 12. Custom converters

For a format the built-in types don't cover, pass any object with `parse` and
`format` methods as `Field(converter=...)`. It works with any annotation:

```python
class Hex:
    def parse(self, text: str) -> int:
        return int(text, 16)

    def format(self, value: int) -> str:
        return f"{value:X}"


class Packet(Record, layout=Fixed()):
    flags: Annotated[int, Field(1, 4, converter=Hex())]
    length: Annotated[int, Field(5, 8, pad="0")]


assert Packet.format(Packet(flags=255, length=12)) == "FF  0012"
assert Packet.parse("FF  0012") == Packet(255, 12)
```

`parse` gets the text after stripping and null handling, and `format` returns text
that punchcard then pads and aligns. A converter field is left-aligned unless you set
`align`. Raise `ValueError` for input you can't convert. punchcard turns it into a
`ParseError` or `FormatError` that names the line and field:

```python
try:
    Packet.parse("zz  0012", line_no=7)
except ParseError as error:
    assert str(error) == (
        "line 7, field 'flags' (cols 1-4): could not parse 'zz  ' as int: "
        "invalid literal for int() with base 16: 'zz'"
    )
else:
    raise AssertionError("expected a ParseError")
```

A converter replaces the built-in conversion, so `fmt`, `implied_decimals`, `signed`,
`true_values` and `false_values` can't be combined with it.

A converter is also the way to read a format punchcard is strict about. ISO
timestamps that write UTC as `Z` (`2026-12-07T09:30:00Z`) are rejected by a plain
`datetime` field, because Python writes that offset back as `+00:00`, not `Z`:

```python
class Event(Record, layout=Delimited()):
    name: str
    at: datetime


try:
    Event.parse("deploy,2026-12-07T09:30:00Z")
except ParseError as error:
    assert error.field == "at"
else:
    raise AssertionError("expected a ParseError")
```

Built-in support for `Z` is planned for a later version. Until then, a short converter
reads and writes it:

```python
from datetime import UTC


class UtcZ:
    """An aware datetime written in UTC with a "Z", such as 2026-12-07T09:30:00Z."""

    def parse(self, text: str) -> datetime:
        value = datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
        if self.format(value) != text:  # strptime also accepts "2026-12-7T9:30:00Z"
            raise ValueError("expected YYYY-MM-DDTHH:MM:SSZ")
        return value

    def format(self, value: datetime) -> str:
        if value.tzinfo is None:
            raise ValueError("a naive datetime has no UTC time")
        return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class UtcEvent(Record, layout=Delimited()):
    name: str
    at: Annotated[datetime, Field(converter=UtcZ())]


event = UtcEvent.parse("deploy,2026-12-07T09:30:00Z")
assert event.at == datetime(2026, 12, 7, 9, 30, tzinfo=UTC)
assert UtcEvent.format(event) == "deploy,2026-12-07T09:30:00Z"
```

## 13. Bad lines: skip or collect

By default `read` raises at the first bad line. `errors="skip"` drops bad lines and
keeps reading. Each line's error goes on the reader's `errors` list:

```python
lines = [Payment.format(payment), bad, Payment.format(payment)]  # `bad` is from section 5

reader = Payment.read(lines, errors="skip")
assert list(reader) == [payment, payment]
assert [str(e) for e in reader.errors] == [
    "line 2, field 'amount' (cols 12-21): could not parse '00012A4567' as Decimal"
]
```

`errors="collect"` reads every line, then raises one `ErrorGroup` with all the errors
at the end. The good records are kept on the reader's `records` list, so the whole
file's good records are in memory. Use `"skip"` for files too large for that.

```python
from punchcard import ErrorGroup

reader = Payment.read(lines, errors="collect")
try:
    for p in reader:
        pass
except ErrorGroup as group:
    assert [e.line_no for e in group.exceptions] == [2]
else:
    raise AssertionError("expected an ErrorGroup")
assert reader.records == [payment, payment]
```

`ErrorGroup` is both a `PunchcardError` and an `ExceptionGroup`, so
`except* ParseError` catches it too. Some problems end the read in any mode,
because nothing after them can be trusted, such as a delimited header that doesn't
match.

## 14. Files with several record types

Many files mix record types: a header line, detail lines, and a trailer. Declare one
class per type, then tell `MultiRecord` where the type code is and which class each
code means:

```python
from punchcard import MultiRecord, RawLine


def cents(start: int, end: int) -> Field:
    """Money as zero-padded cents, as used by several of the record types."""
    return Field(start, end, implied_decimals=2, align="right", pad="0")


class BatchStart(Record, layout=Fixed(length=20)):
    kind: Annotated[str, Field(1, 1, const=True)] = "H"
    batch: Annotated[str, Field(2, 9)] = ""
    run_date: Annotated[date, Field(10, 17, fmt="%Y%m%d")] = date(2026, 12, 6)


class Line(Record, layout=Fixed(length=20)):
    kind: Annotated[str, Field(1, 1, const=True)] = "D"
    amount: Annotated[Decimal, Field(2, 11, implied_decimals=2, signed="overpunch", pad="0")] = (
        Decimal(0)
    )


class BatchEnd(Record, layout=Fixed(length=20)):
    kind: Annotated[str, Field(1, 1, const=True)] = "T"
    count: Annotated[int, Field(2, 7, pad="0")] = 0
    total: Annotated[Decimal, cents(8, 17)] = Decimal(0)


batch_file = MultiRecord[BatchStart | Line | BatchEnd](
    discriminator=Field(1, 1),
    types={"H": BatchStart, "D": Line, "T": BatchEnd},
)

batch = [
    BatchStart(batch="B-17"),
    Line(amount=Decimal("19.99")),
    Line(amount=Decimal("-5.00")),
    BatchEnd(count=2, total=Decimal("14.99")),
]
assert batch_file.write("batch.txt", batch) == 4
with open("batch.txt", encoding="utf-8") as f:
    assert f.read() == (
        "HB-17    20261206   \nD000000199I         \nD000000050}         \nT0000020000001499   \n"
    )
```

Each line is parsed by the class its code selects. `match` is a natural way to handle
the results:

```python
total = Decimal(0)
for record in batch_file.read("batch.txt"):
    match record:
        case Line(amount=amount):
            total += amount
        case BatchEnd(count=count, total=expected):
            assert count == 2
            assert total == expected
assert total == Decimal("14.99")
```

A code that isn't in `types` is a `ParseError` by default. Pass `on_unknown="skip"`
to drop such lines, or `on_unknown="raw"` to get each one as a `RawLine`. `write`
writes a `RawLine` back unchanged, so unknown lines can pass through a
read-modify-write:

```python
passthrough = MultiRecord[BatchStart | Line | BatchEnd](
    Field(1, 1), {"H": BatchStart, "D": Line, "T": BatchEnd}, on_unknown="raw"
)
records = list(passthrough.read(["HB-17    20261206\n", "Xsomething else\n"]))
assert records[1] == RawLine(line_no=2, text="Xsomething else")
```

Some rules:

- All the types must be `Fixed`, or all `Delimited`. For delimited files the
  discriminator is a 1-based column number, such as `discriminator=1`. Delimited
  types can't have a header, and they must use the same `sep`, `quotechar`,
  `escapechar` and `quoting`.
- Fixed types may have different lengths, but then each must declare `length`.
- `read` takes the same `errors=` and `skip_blank=` options as `Record.read`.
- A `const` field at the discriminator, like `kind` here, must match the type's code.
  Otherwise the lines a type writes would be read back as another type (see below).
- `MultiRecord[BatchStart | Line | BatchEnd](...)` tells a type checker which records
  `read` returns. Without it, mypy can't work out the type from the dict.

```python
try:
    MultiRecord(Field(1, 1), {"H": BatchStart, "X": Line})
except SchemaError as error:
    assert str(error) == (
        "MultiRecord type 'X' is Line, but its constant field 'kind' at the "
        "discriminator (cols 1-1) writes 'D'; the code and the constant must agree"
    )
else:
    raise AssertionError("expected a SchemaError")
```

`cents` above is a plain function that returns a `Field`, so options shared by several
fields are written once. A type alias can't carry them yet: an alias such as
`Annotated[Decimal, Field(implied_decimals=2)]` combined with a field's own
`Field(8, 17)` would be two `Field`s in one annotation, which is a `SchemaError`.

## 15. Using with Pydantic

punchcard has no Pydantic adapter because it doesn't need one. Records are standard
dataclasses, and Pydantic works with dataclasses as they are. Three patterns cover
most needs. (Pydantic is not a dependency of punchcard; install it yourself.)

### Validate, serialize and describe records

`TypeAdapter` turns a record class into a Pydantic validator and serializer. Use it
to build records from JSON or a dict, for example from an API, to dump them to JSON,
or to publish a JSON Schema:

```python
from pydantic import TypeAdapter, ValidationError

payments = TypeAdapter(Payment)

from_api = payments.validate_python(
    {"account": "1234567890", "amount": "1250.00", "paid_on": "2026-12-06", "name": "Acme Payroll"}
)
assert from_api == payment
assert payments.dump_json(payment) == (
    b'{"record_type":"6","account":"1234567890","amount":"1250.00",'
    b'"paid_on":"2026-12-06","name":"Acme Payroll","memo":null}'
)
assert payments.json_schema()["required"] == ["account", "amount", "paid_on", "name"]

try:
    payments.validate_python(
        {"account": "1", "amount": "lots", "paid_on": "2026-12-06", "name": "A"}
    )
except ValidationError as error:
    assert error.errors()[0]["loc"] == ("amount",)
else:
    raise AssertionError("expected a ValidationError")
```

Pydantic checks the Python types. punchcard's own options, such as columns, widths
and `const`, are checked when the record is formatted:

```python
wrong_type = payments.validate_python({**payments.dump_python(payment), "record_type": "7"})
try:
    Payment.format(wrong_type)
except FormatError as error:
    assert error.reason == "expected constant '6', got '7'"
else:
    raise AssertionError("expected a FormatError")
```

### Fill your own model from a record

If your application already has a Pydantic model, `from_attributes=True` fills it
from a record's attributes. Fields the model doesn't declare, such as `record_type`,
are left out:

```python
from pydantic import BaseModel


class PaymentOut(BaseModel):
    account: str
    amount: Decimal
    name: str


out = PaymentOut.model_validate(payment, from_attributes=True)
assert out == PaymentOut(account="1234567890", amount=Decimal("1250.00"), name="Acme Payroll")
```

### Validate while reading

To enforce rules beyond the types, such as a pattern or a range, call a Pydantic
model in the record's `__post_init__`. Pydantic's `ValidationError` is a
`ValueError`, so punchcard reports it like any other rejected value
([section 5](#5-errors-tell-you-exactly-where)): as a `ParseError` with the line
number. With `errors="skip"` or `"collect"`, those lines are set aside like other bad
lines.

```python
from pydantic import Field as Rule


class AccountRules(BaseModel):
    account: Annotated[str, Rule(pattern=r"^[0-9]{10}$")]
    amount: Annotated[Decimal, Rule(gt=0)]


class CheckedPayment(Record, layout=Fixed(length=60), kw_only=True):
    record_type: Annotated[str, Field(1, 1, const=True)] = "6"
    account: Annotated[str, Field(2, 11)]
    amount: Annotated[Decimal, Field(12, 21, implied_decimals=2, pad="0")]
    paid_on: Annotated[date, Field(22, 29, fmt="%Y%m%d")]
    name: Annotated[str, Field(32, 51)]
    memo: Annotated[str | None, Field(52, 60)] = None

    def __post_init__(self) -> None:
        AccountRules(account=self.account, amount=self.amount)


free = line.replace("0000125000", "0000000000")  # an amount of 0.00
assert CheckedPayment.parse(line).amount == Decimal("1250.00")
try:
    CheckedPayment.parse(free, line_no=3)
except ParseError as error:
    assert error.line_no == 3
    assert "Input should be greater than 0" in error.reason
else:
    raise AssertionError("expected a ParseError")
```

`pydantic.Field` is imported as `Rule` here so it doesn't clash with punchcard's
`Field`.

## 16. Types

| Annotation | Read | Write | Options |
|---|---|---|---|
| `str` | as-is, after stripping (fixed-width: the padded side; delimited: surrounding whitespace) | as-is | `align`, `pad`, `strip` |
| `int` | ASCII digits | digits | `pad` (e.g. `"0"`), `signed` |
| `Decimal` | exact; `12.34`, or `1234` with `implied_decimals=2` | exact, never rounded | `implied_decimals`, `pad`, `signed` |
| `float` | plain decimal text | shortest exact text, no exponent | `pad`, `signed` |
| `bool` | any of `true_values` / `false_values`, any case | the first of each | `true_values`, `false_values` |
| `date` | `fmt`, or ISO `YYYY-MM-DD`; must match exactly | `fmt`, or ISO | `fmt` |
| `datetime` | `fmt`, or ISO `YYYY-MM-DDTHH:MM:SS`; must match exactly | `fmt`, or ISO | `fmt` |
| `time` | `fmt`, or ISO `HH:MM:SS`; must match exactly | `fmt`, or ISO | `fmt` |
| an `Enum` | by value | `.value` | `signed`, for `int` values |
| `Literal[...]` | one of the values | as-is | `signed`, for `int` values |
| anything | your converter's `parse` | your converter's `format` | `converter` |

Any of these can be made optional with `| None`. With `%Y` in `fmt`, years must be
1000–9999. ISO timestamps with `Z` for UTC need a converter for now
([section 12](#12-custom-converters)).

## Where next

- [reference.md](reference.md) lists every option of `Field`, `Fixed`, `Delimited`,
  `read`, `write` and `MultiRecord`, with its default.
- [design.md](design.md) is the full design, including ideas for later versions
  (section 13.1).
