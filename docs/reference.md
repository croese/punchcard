# punchcard reference

Every option, with its default. For a guided tour, read [example.md](example.md)
first. Everything below is importable from `punchcard`.

## Contents

- [Records](#records): `Record`, `parse`, `format`, `read`, `write`, `schema_of`
- [Field options](#field-options)
- [Fixed layout](#fixed-layout)
- [Delimited layout](#delimited-layout)
- [Types](#types)
- [Blank fields and None](#blank-fields-and-none)
- [Reading](#reading)
- [Writing](#writing)
- [MultiRecord](#multirecord)
- [Custom converters](#custom-converters)
- [Errors](#errors)

## Records

A record is a class that subclasses `Record` with a `layout=` class argument. It
becomes a dataclass, and each field is described by its annotation:

```python
from decimal import Decimal
from typing import Annotated

from punchcard import Delimited, Field, Fixed, Record


class Detail(Record, layout=Fixed(length=30), kw_only=True):
    kind: Annotated[str, Field(1, 1, const=True)] = "D"
    account: Annotated[str, Field(2, 11)]
    amount: Annotated[Decimal, Field(12, 21, implied_decimals=2, pad="0")]


class Customer(Record, layout=Delimited(header=True)):
    id: int
    email: Annotated[str | None, Field(column="E-Mail")] = None
```

**Class arguments.** `layout` is required: a [`Fixed`](#fixed-layout) or a
[`Delimited`](#delimited-layout). Every other class argument (`kw_only`, `frozen`,
`order`, `eq`, ...) goes to `dataclasses.dataclass`, so don't also apply
`@dataclass`. `slots=True` and `weakref_slot=True` are a `SchemaError`.

**Fields.** Annotate each field with its type, and with `Annotated[T, Field(...)]` to
set options. Fixed fields always need `Field(start, end)`; delimited fields need a
`Field` only to change an option. A field with `dataclasses.field(init=False)` is not
part of the layout. Fields can't use the names of `Record`'s methods (`parse`,
`format`, `read`, `write`).

**Checks.** The class is checked when it is defined. Any problem raises `SchemaError`
naming the class and field: overlapping columns, an unsupported type, an option that
doesn't apply to the type, and so on.

**Validation.** A `__post_init__` that raises `ValueError` turns the line into a
`ParseError` (`"Detail rejected the values: ..."`), with its line number.

**Subclasses.** A subclass of a record is a record too, and needs its own `layout=`.
It may reuse the parent's: `layout=schema_of(Parent).layout`.

| Class method | Does | Returns |
|---|---|---|
| `parse(line, *, line_no=None)` | Parse one line. A trailing line ending is ignored. `line_no` only labels errors. | a record |
| `format(obj)` | Format one record. | the line, without a line ending |
| `read(source, *, encoding, errors, skip_blank)` | Read records lazily. See [Reading](#reading). | a `RecordReader` |
| `write(dest, records, *, encoding, newline)` | Write records. See [Writing](#writing). | the number of records |

**`schema_of(cls)`** returns a record class's compiled `Schema`. It raises `TypeError`
for any other class. The schema has the following public attributes:

| Attribute | Value |
|---|---|
| `record_type` | the record class |
| `layout` | its `Fixed` or `Delimited` |
| `length` | Fixed: the record length. Delimited: `None`. |
| `gaps()` | Fixed: the column ranges `(start, end)` no field covers. Delimited: `[]`. |

```python
from punchcard import schema_of

assert schema_of(Detail).length == 30
assert schema_of(Detail).gaps() == [(22, 30)]
```

## Field options

`Field(start=None, end=None, *, ...)`. Every option after `end` is keyword-only.
"Fixed only" options are a `SchemaError` on a delimited field, and `column` is one
on a fixed-width field.

| Option | Default | Applies to | Meaning |
|---|---|---|---|
| `start` | — | Fixed only, required | First column, 1-based. |
| `end` | — | Fixed only, required | Last column, 1-based and inclusive: `Field(18, 27)` is 10 characters. |
| `column` | the field name | Delimited only | The column's header name. Must be non-empty, without surrounding spaces, and unique. |
| `fmt` | ISO 8601 | `date`, `datetime`, `time` | A `strftime`/`strptime` format. Text must match it exactly; see [Types](#types). |
| `align` | `"right"` for numbers, `"left"` for the rest | Fixed only | `"left"` or `"right"`. Numbers include `int`, `Decimal`, `float`, and an `Enum` or `Literal` of `int` values. |
| `pad` | `" "` | Fixed only | One character that fills the rest of the field. A `str` field with any pad but `" "` needs `strip=False`. A digit pad (such as `"0"`) can't be used on a left-aligned number. |
| `implied_decimals` | `0` | `Decimal` | Digits after an implied decimal point: `"0001234"` with `2` is `Decimal("12.34")`. The text then has no `.`. A value with more decimal places is a `FormatError`, never rounded. |
| `signed` | `None` (unsigned) | `int`, `Decimal`, `float`, and an `Enum` or `Literal` of `int` values | How a sign is written: `"minus"`, `"leading"`, `"trailing"` or `"overpunch"`. See [Signs](#signs). |
| `true_values` | `("Y", "1", "T", "TRUE")` | `bool` | Text that reads as `True`, in any case. The first is written. |
| `false_values` | `("N", "0", "F", "FALSE")` | `bool` | Text that reads as `False`, in any case. The first is written. Neither tuple may be empty, contain `""`, or overlap the other (ignoring case). |
| `null_values` | `("",)` | Optional fields (`T \| None`) | Text that reads as `None`, compared after stripping. Required fields ignore it. |
| `strip` | `True` | all | On read, remove padding (Fixed: the padded side only) or surrounding whitespace (Delimited). `False` keeps the text exactly as the file has it. |
| `const` | `False` | all; needs a default | The value must equal the field's default, on read and on write. |
| `converter` | `None` | any annotation | A [custom converter](#custom-converters) that replaces the built-in conversion. Can't be combined with `fmt`, `implied_decimals`, `signed`, `true_values` or `false_values`. |

### Signs

| `signed=` | Writes `-42` / `42` as | Also reads |
|---|---|---|
| `None` | an error / `42` | no sign at all |
| `"minus"` | `-42` / `42` | — (a `+` is an error) |
| `"leading"` | `-42` / `+42` | `42` as positive |
| `"trailing"` | `42-` / `42+` | `42` as positive |
| `"overpunch"` | `4K` / `4B` | `42` as positive |

- The sign counts toward the field width.
- With zero padding, the padding goes after a leading sign: `-0000042`.
- Overpunch puts the sign in the last digit, as in mainframe zoned decimals: `{` and
  `A`–`I` are +0 to +9, and `}` and `J`–`R` are −0 to −9.
- Signed `Decimal` and `float` fields keep a negative zero (`-0`, or `}` with
  overpunch). An `int` has none: `"-0"` reads as `0`.
- An `Enum` or `Literal` with a negative `int` value needs `signed=`.

## Fixed layout

`Fixed(length=None, fill=" ", on_short="pad", on_long="error")`

| Option | Default | Meaning |
|---|---|---|
| `length` | the largest field `end` | The record length. A field past it is a `SchemaError`. |
| `fill` | `" "` | One character, written into columns no field covers. |
| `on_short` | `"pad"` | A line shorter than `length`: `"pad"` treats the missing columns as spaces (many tools trim trailing blanks); `"error"` is a `ParseError`. |
| `on_long` | `"error"` | A line longer than `length`: `"error"` is a `ParseError`; `"ignore"` drops the extra characters. |

Fields may leave gaps, which reading ignores, but they may not overlap.

## Delimited layout

`Delimited(sep=",", quotechar='"', escapechar=None, quoting="minimal", header=False,
header_match="names", extra_columns="error")`

Columns follow the order of the fields in the class.

| Option | Default | Meaning |
|---|---|---|
| `sep` | `","` | The separator, one character, such as `"\t"` or `"\|"`. |
| `quotechar` | `'"'` | The quote character, or `None` (which needs `quoting="none"`). |
| `escapechar` | `None` | Escapes quote characters inside values. Without one, they are doubled (`""`). |
| `quoting` | `"minimal"` | When writing, which values get quoted: `"minimal"` (only values that need it), `"all"`, `"nonnumeric"` (all but numbers) or `"none"`. With `"none"` and no `escapechar`, a value containing `sep`, `quotechar` or a line break is a `FormatError`. On read, quotes are honoured for every setting except `"none"`. |
| `header` | `False` | `True`: the first non-empty row is a header on read, and `write` writes one first. |
| `header_match` | `"names"` | How the header is checked: `"names"` matches columns by name, in any order; `"exact"` needs exactly the expected names, in order; `"ignore"` skips the row unchecked. |
| `extra_columns` | `"error"` | Columns the record doesn't define: `"error"` is a `ParseError`; `"ignore"` drops them. |

`sep`, `quotechar` and `escapechar` must differ from each other and can't be line
breaks. With `header_match="names"`, a column missing from the header takes its
field's default; if the field has none, the header is a `ParseError`. A byte-order mark before
the header is ignored, however the file was opened.

## Types

| Annotation | Read | Write |
|---|---|---|
| `str` | the text, after stripping | as-is |
| `int` | ASCII digits | digits |
| `Decimal` | ASCII digits with an optional `.`, or only digits with `implied_decimals`; exact | exact, never rounded |
| `float` | ASCII digits with an optional `.`; text too large for a float is an error | the shortest text that reads back exactly, always with a `.` and never an exponent (`3.0`, `0.0000001`) |
| `bool` | any of `true_values` / `false_values`, ignoring case | the first of each |
| `date` | `fmt`, or ISO `2026-12-06` | the same |
| `datetime` | `fmt`, or ISO `2026-12-06T09:30:00`, with an offset such as `+05:30` if it has one | the same |
| `time` | `fmt`, or ISO `09:30:00` | the same |
| an `Enum` | by value | `.value` |
| `Literal[...]` | one of the values | as-is |

- **Numbers** accept only ASCII digits, a single `.` where allowed, and a sign only
  as `signed=` allows. `"1_000"`, `"1e3"`, inner spaces and non-ASCII digits are
  errors. Leading zeros are fine.
- **`float` values** may also be an `int`, written as a float (`3` is written as
  `3.0`). An `int` with no exact float value is a `FormatError`, never rounded.
  `implied_decimals` isn't allowed on `float`; use `Decimal`.
- **Dates and times** must match exactly: the parsed value, formatted again, must
  give the same text. That rejects `"2024111"` with `%Y%m%d`, ISO week dates, a space
  in place of `T`, and `Z` for UTC (use a [custom converter](#custom-converters)).
  With `%Y` in `fmt`, years must be 1000–9999.
- **`Enum` and `Literal`** values must be all `str` or all `int`; `bool` values, a mix
  of the two, and an empty `Enum` are a `SchemaError`. `str` values match exactly,
  case included. `int` values follow the `int` rules, including `signed=`, and
  count as numbers for `align` and `pad`.
- **`bool` is not `int`:** `True` in an `int` field is a `FormatError`, and so is a
  value of any other wrong type.
- Any other annotation needs a `converter`, or is a `SchemaError`.

## Blank fields and None

A field is blank when its text is empty after stripping. In a fixed-width file, a
field of only spaces is blank whatever its `pad`.

| Field | Blank text reads as |
|---|---|
| Optional (`T \| None`) | `None`. So does any text in `null_values`. |
| required `str` | `""` |
| any other required type | the field's default; a `ParseError` if it has none |

`None` is written as spaces in a fixed-width file and as an empty cell in a
delimited one. A blank `const` field is a mismatch, not its default.

## Reading

`Record.read(source, *, encoding="utf-8-sig", errors="raise", skip_blank=True)`

| Parameter | Default | Meaning |
|---|---|---|
| `source` | — | A path (`str` or `os.PathLike`), an open text file, or any iterable of lines. |
| `encoding` | `"utf-8-sig"` | Used only when `source` is a path. The default also reads plain UTF-8 and ignores a byte-order mark. |
| `errors` | `"raise"` | What a bad line does: `"raise"`, `"skip"` or `"collect"` (see below). |
| `skip_blank` | `True` | Skip empty lines. A line of spaces is not empty: it's a record. |

Reading is lazy: one line at a time, so a file of any size uses little memory. `\n`,
`\r\n` and `\r` line endings are all accepted. Line numbers count every physical
line, skipped ones included. A delimited record whose quoted value spans several
lines is reported at its first line.

The `RecordReader` that `read` returns is an iterator and a context manager:

| Member | Meaning |
|---|---|
| `errors` | The `ParseError` of every bad line so far (`"skip"` and `"collect"`). |
| `records` | Every good record so far (`"collect"` only; otherwise empty). |
| `close()` | Stop reading. Closes the file only if `read` opened it from a path. |

| `errors=` | A bad line... |
|---|---|
| `"raise"` | raises its `ParseError` and stops the read. |
| `"skip"` | is dropped, and its error goes on `errors`. |
| `"collect"` | is dropped as with `"skip"`, and good records are also kept on `records`. When the input is exhausted, one `ErrorGroup` with every error is raised, if there was any. Stopping early raises nothing. `records` holds every good record in memory, so use `"skip"` for very large files. |

A delimited header that doesn't match, or a malformed header line, raises in every
mode. After a malformed CSV record, reading continues with the next line.

## Writing

`Record.write(dest, records, *, encoding="utf-8", newline="\n")`

| Parameter | Default | Meaning |
|---|---|---|
| `dest` | — | A path (`str` or `os.PathLike`) or an open text file. |
| `records` | — | Any iterable of records of this class. Any other object is a `FormatError`. |
| `encoding` | `"utf-8"` | Used only when `dest` is a path. No byte-order mark is written. |
| `newline` | `"\n"` | `"\n"`, `"\r\n"` or `"\r"`, written after every line, the last included. |

`write` returns the number of records written; a header row isn't counted. A path is
opened, written and closed; an open file is left open. A `FormatError` stops the
write, and the lines before it stay in the destination. Nothing is ever truncated or
rounded.

## MultiRecord

`MultiRecord(discriminator, types, on_unknown="error")` reads and writes files whose
lines are of several record types:

```python
from punchcard import MultiRecord


class Header(Record, layout=Fixed(length=30)):
    kind: Annotated[str, Field(1, 1, const=True)] = "H"
    batch: Annotated[str, Field(2, 9)] = ""


batches = MultiRecord[Header | Detail](Field(1, 1), {"H": Header, "D": Detail})
records = list(batches.read(["H17\n", Detail.format(Detail(account="1", amount=Decimal(5)))]))
assert records == [Header(batch="17"), Detail(account="1", amount=Decimal(5))]
```

| Parameter | Default | Meaning |
|---|---|---|
| `discriminator` | — | Where each line's type code is. Fixed types: `Field(start, end)`, with no other options. Delimited types: a 1-based column number. |
| `types` | — | A mapping from type code to record class. Codes are non-empty strings without surrounding spaces; the code read from a line is stripped before the lookup. |
| `on_unknown` | `"error"` | A line whose code isn't in `types`: `"error"` (a `ParseError`), `"skip"` (dropped) or `"raw"` (a `RawLine`). |

- **All the types** are `Fixed`, or all are `Delimited`.
- **Fixed types** of different lengths must each declare `Fixed(length=...)`.
- **Delimited types** can't have a header, and must use the same `sep`, `quotechar`,
  `escapechar` and `quoting`.
- **A `const` field exactly at the discriminator** (same columns, or same column)
  must write its type's own code.
- Breaking any of these rules is a `SchemaError` when the `MultiRecord` is created.

`MultiRecord.read(source, *, encoding="utf-8-sig", errors="raise", skip_blank=True)`
works as [`Record.read`](#reading); a line with an unknown code counts as a bad line
only with `on_unknown="error"`.

`MultiRecord.write(dest, records, *, encoding="utf-8", newline="\n")` formats each
record with its own class. A `RawLine` is written as its text, unchanged. Any other
object whose exact type isn't in `types` is a `FormatError`.

`RawLine(line_no, text)` holds an unknown line: `line_no` is where it was read, and
`text` is the line without its line ending.

Write `MultiRecord[A | B](...)` so a type checker knows which records `read` returns.
There is no `parse` or `format`; use the record classes' own.

## Custom converters

A converter is any object with these two methods (the `Converter` protocol):

```python
class Hex:
    def parse(self, text: str) -> int:
        return int(text, 16)

    def format(self, value: int) -> str:
        return f"{value:X}"


class Packet(Record, layout=Fixed()):
    flags: Annotated[int, Field(1, 4, converter=Hex())]


assert Packet.parse("FF  ").flags == 255
```

- `parse` gets the text after stripping and null handling, and `format` returns text
  before padding and alignment.
- A converter is never called with `None`.
- Blank text follows the annotated type: a required `str` field passes `""` to
  `parse`, and any other required field uses its default (or is a `ParseError`).
- A `ValueError` from either method becomes a `ParseError` or `FormatError` that
  names the line and field. Other exceptions propagate unchanged.
- `format` must return a `str`, or it's a `FormatError`.
- A converter field is left-aligned unless you set `align`.

## Errors

```
PunchcardError
├── SchemaError    a record class or MultiRecord is defined wrongly
├── ParseError     a line can't be read
├── FormatError    a record can't be written
└── ErrorGroup     every ParseError of a read with errors="collect"
```

`str(error)` reads like `line 7, field 'amount' (cols 18-27): could not parse
'00012A4567' as Decimal`. `ParseError` and `FormatError` have these attributes, each
`None` when it doesn't apply:

| Attribute | Value |
|---|---|
| `reason` | What went wrong, without the location. |
| `line_no` | The 1-based line number. |
| `field` | The field name. |
| `columns` | Fixed: the field's `(start, end)`. |
| `column_index` | Delimited: the field's 1-based column. |
| `raw` | The text that failed: the field's text, or the whole line. |
| `record_type` | The record class. |

`error.with_context(line_no=...)` returns a copy with the line number filled in.

`ErrorGroup` is both a `PunchcardError` and an `ExceptionGroup`: `exceptions` is a
tuple of `ParseError`s, and `except* ParseError` catches them.
