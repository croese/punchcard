# punchcard by example

A worked example of everything punchcard supports so far. It follows one
fixed-width payments file from definition to reading, writing and error handling,
then a pipe-delimited customer file with a header row.

**Status:** milestone 2, fixed-width and delimited records. More types and
multi-record files arrive in milestone 3. See
[What's not here yet](#whats-not-here-yet).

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

**Reference**

10. [Types](#10-types)
- [What's not here yet](#whats-not-here-yet)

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

## 10. Types

| Annotation | Read | Write | Options |
|---|---|---|---|
| `str` | as-is, after stripping (fixed-width: the padded side; delimited: surrounding whitespace) | as-is | `align`, `pad`, `strip` |
| `int` | ASCII digits | digits | `pad` (e.g. `"0"`) |
| `Decimal` | exact; `12.34`, or `1234` with `implied_decimals=2` | exact, never rounded | `implied_decimals`, `pad` |
| `date` | `fmt`, or ISO `YYYY-MM-DD`; must match exactly | `fmt`, or ISO | `fmt` |

Any of these can be made optional with `| None`. Numbers are unsigned for now. With
`%Y` in `fmt`, years must be 1000–9999.

## What's not here yet

| Coming in | What |
|---|---|
| Milestone 3 | `bool`, `float`, enums, `Literal`, `datetime`, `time`; signed numbers and overpunch; custom converters; `errors="skip"` and `"collect"`; `MultiRecord` for header/detail/trailer files |
| Milestone 4 | Full option reference, the optional pydantic adapter, and the first PyPI release |

The full plan is in [design.md](design.md).
