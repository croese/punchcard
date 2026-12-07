<p align="center"><img src="../logo/punchcard-logo.svg" alt="punchcard" width="480"></p>

# punchcard — Design Document

> **Name:** imported as `punchcard`; published on PyPI as **`pypunchcard`**. See [Naming](#12-naming).

## 1. Summary

`punchcard` is a dependency-free Python library for **reading and writing flat files**, both **delimited** (CSV, TSV, pipe, etc.) and **fixed-width**. Records map to **typed Python dataclasses**. One class definition drives parsing and formatting in both directions. Files that mix several record types (header / detail / trailer) are first-class.

Target users are application developers who work with bank, payroll, insurance, EDI-like, mainframe, and vendor export files. They currently hand-roll string slicing and type conversion.

## 2. Goals

1. **One model, both directions.** The same class reads a line into an object and formats an object back into an identical line (round-trip safe).
2. **Delimited and fixed-width** behind one consistent API.
3. **Specs translate directly.** Fixed-width positions are **1-based and inclusive**, matching how vendor specs are written, so you can copy `Columns 18–27` straight from a PDF.
4. **Multi-record files.** A discriminator field selects the record class for each line.
5. **Streaming.** Reading is lazy (one line at a time); writing accepts any iterable. Multi-GB files must work in constant memory.
6. **Precise errors.** Every failure reports line number, field name, column range, raw text, and reason.
7. **Zero runtime dependencies.** Standard library only. Python **3.12+**.
8. **Fully typed.** Ships `py.typed`; public API passes `mypy --strict`.

## 3. Non-goals (v1)

- DataFrame integration (users can call `pandas.DataFrame(records)` themselves).
- Schema inference from sample files.
- COBOL copybook import (candidate for v2).
- Binary / packed-decimal (COMP-3) fields (candidate for v2).
- A Pydantic or attrs adapter. Records are standard dataclasses, so Pydantic already works with them unchanged: `TypeAdapter(Record)` validates and serializes them, `Model.model_validate(record, from_attributes=True)` fills an app's own model, and a model called in `__post_init__` turns validation failures into `ParseError`s with line numbers (§7). Milestone 4 documents these patterns instead (§11). Records declared as Pydantic models are a v2 idea (§13.1).
- Async I/O.

## 4. Locked decisions

| Decision | Choice | Rationale |
|---|---|---|
| Model base | Standard `dataclasses` + `typing.Annotated` metadata | Lightweight, zero deps, familiar |
| Declaring a record | Subclass `Record` with a `layout=` class argument; no decorators | One line, and type checkers see the dataclass `__init__` and typed `parse`/`read`/… (PEP 681 `dataclass_transform`). A decorator can't add methods mypy can see. |
| Fixed-width positions | **1-based, inclusive** `start`, `end` | Matches vendor specs; no mental translation |
| Fixed-width layout | **Explicit positions on every field** | Gaps and overlaps are visible and checkable; no silent drift |
| Delimited field order | Dataclass field order by default; header name override available | Matches the common case with minimal boilerplate |
| Truncation on write | **Error by default** | Silent truncation corrupts data |
| Min Python | **3.12** | PEP 695 generics (`class Converter[T]`), built-in `ExceptionGroup`, `typing.override`. 3.10 is end-of-life (Oct 2026) and 3.11 ends Oct 2027, before this library will be mature. Matches the owner's other projects. |
| Project management | **uv** for environments, dependencies, lockfile, builds, and publishing; `uv_build` backend | One fast tool; reproducible via `uv.lock` |

## 5. Public API

### 5.1 Defining records

```python
from datetime import date
from decimal import Decimal
from typing import Annotated

from punchcard import Delimited, Field, Fixed, Record


# kw_only lets a defaulted const field come first, in spec order
class Detail(Record, layout=Fixed(length=94), kw_only=True):
    record_type: Annotated[str, Field(1, 1, const=True)] = "6"
    account: Annotated[str, Field(2, 17)]
    amount: Annotated[Decimal, Field(18, 27, implied_decimals=2, align="right", pad="0")]
    effective: Annotated[date, Field(28, 35, fmt="%Y%m%d")]
    name: Annotated[str, Field(36, 57)]
    memo: Annotated[str | None, Field(58, 94)] = None


class Customer(Record, layout=Delimited(sep="|", header=True)):
    id: int
    name: str
    signup: Annotated[date, Field(fmt="%m/%d/%Y")]
    email: Annotated[str | None, Field(column="E-Mail")] = None
```

- **Subclassing `Record` is the only way to declare a record.** There is no `@record` decorator. `Record` is marked with `typing.dataclass_transform` (PEP 681), and its `__init_subclass__` turns each subclass into a dataclass and compiles its schema. Type checkers therefore see the generated `__init__`, and the classmethods `parse`, `format`, `read` and `write` are typed with `Self` (so `Detail.parse(...)` is a `Detail`).
- `layout=` is **required**. Every other class argument is passed through to `dataclasses.dataclass` (`kw_only`, `frozen`, `order`, `eq`, …), **except `slots` and `weakref_slot`**, which raise `SchemaError`. `dataclass(slots=True)` has to build a new class, and `__init_subclass__` can't replace the class being defined. Streaming reads already keep memory low, so slots aren't needed in v1. If they're wanted later, a metaclass can add them without breaking existing record classes (see §13).
- Don't apply `@dataclass` to a record class: `Record` already does. Document this; detecting it is not required.
- A subclass of a record class is itself a record and must pass its own `layout=` (it may reuse the parent's). Fields are inherited following normal dataclass rules.
- Fields without `Annotated[..., Field(...)]` are allowed **only for `Delimited`**, with default options.
- The schema is validated **at class-definition time** (see §8). Problems raise `SchemaError`.
- **Reserved names:** `parse`, `format`, `read` and `write` (and any other attribute `Record` defines) can't be used as field names. Using one is a `SchemaError`. Call this out in user docs: `format` is a plausible field name, so suggest `format_code` or similar.

**Inspecting a schema.** `schema_of(cls) -> Schema[T]` is the public way to look at a record class's compiled layout. It is a module-level function, like `dataclasses.fields()`, so it adds no names to record classes. It raises `TypeError` for a class that isn't a record. The public members of `Schema` are:

| Member | Meaning |
|---|---|
| `record_type` | The record class |
| `layout` | The `Fixed` or `Delimited` instance |
| `length` | Fixed: record length (declared, or derived from `max(end)`). Delimited: `None` |
| `gaps()` | Fixed: column ranges no field covers, 1-based inclusive, in order. Delimited: `[]` |

Everything else on `Schema`, and where it is stored on the class, is internal.

### 5.2 `Field(...)` options

```python
Field(
    start: int | None = None,      # Fixed only: 1-based inclusive
    end: int | None = None,        # Fixed only: 1-based inclusive; width = end - start + 1
    *,
    column: str | None = None,     # Delimited only: header name override
    fmt: str | None = None,        # date/datetime/time strftime format
    align: Literal["left", "right"] | None = None,  # Fixed only; default: left for str, right for numbers
    pad: str | None = None,        # Fixed only; single char; default " " (numbers may set "0")
    implied_decimals: int = 0,     # Decimal only: "0001234" with 2 -> Decimal("12.34")
    signed: Literal["minus", "leading", "trailing", "overpunch"] | None = None,
    true_values: tuple[str, ...] = ("Y", "1", "T", "TRUE"),   # bool only, case-insensitive
    false_values: tuple[str, ...] = ("N", "0", "F", "FALSE"),
    null_values: tuple[str, ...] = ("",),   # after stripping; Optional fields only: maps to None
    strip: bool = True,            # Fixed: strip pad chars on the padded side only; Delimited: surrounding whitespace, quoted values too
    const: bool = False,           # value must equal the dataclass default, on read and on write
    converter: Converter | None = None,  # custom; overrides built-in conversion
)
```

Rules:
- In a `Fixed` record, `start` and `end` are **required** on every field.
- In a `Delimited` record, `start`, `end`, `align`, and `pad` are **forbidden**.
- Positional `Field(1, 1)` means `start=1, end=1`.
- **Stripping (Fixed):** only the padded side is stripped: trailing pad for left-aligned fields, leading pad for right-aligned ones. Leading spaces in left-aligned text survive, which round trips need.
- **Pad characters at the padded edge of text are lost.** `"ab "` in a left-aligned field reads back as `"ab"` (likewise leading pad in right-aligned text). That's inherent to fixed-width files; user docs must say so, and round-trip tests must not generate such values. Set `strip=False` to keep the raw text.
- **Stripping (Delimited):** surrounding whitespace is stripped from every value, **quoted ones included**: `csv` removes the quotes before punchcard sees the value, so it can't tell them apart. `" Ann "` and `"  Ann  "` both read as `"Ann"`. Data where surrounding whitespace matters needs `strip=False`; say so in user docs.
- **A `str` field with a non-space `pad` must set `strip=False`**, otherwise `SchemaError`. Stripping a pad like `"0"` deletes real data: `"0012"` zero-padded to `"000012"` would read back as `"12"`. Numeric fields are unaffected (`"000012"` is still 12).

### 5.3 Layouts

```python
Fixed(
    length: int | None = None,     # expected record length; None = derive from max(end)
    fill: str = " ",               # char written into gaps between fields
    on_short: Literal["error", "pad"] = "pad",   # line shorter than length on read
    on_long: Literal["error", "ignore"] = "error",
)

Delimited(
    sep: str = ",",
    quotechar: str | None = '"',
    escapechar: str | None = None,
    quoting: Literal["minimal", "all", "nonnumeric", "none"] = "minimal",
    header: bool = False,          # read: expect & validate header; write: emit header
    header_match: Literal["exact", "names", "ignore"] = "names",
    extra_columns: Literal["error", "ignore"] = "error",
)
```

`Delimited` should be implemented on top of the standard `csv` module (a custom `csv.Dialect` built from these options). Do not write a hand-rolled quote parser.

**Delimited rules** (settled in milestone 2):

- **Options are validated in `Delimited.__post_init__`** (a `SchemaError`, not a `csv` error on first use): `sep` is one character, not a line break, and differs from `quotechar` and `escapechar`; `quotechar` and `escapechar` differ; enum-like options have valid values. **`quotechar=None` requires `quoting="none"`**: it does not switch `quoting` for you, because one option silently changing another is surprising.
- **Columns:** a field's column is its position in the class. `Field(column=...)` only sets the header name. `parse`, `format` and `write` always use class order; only `read` with a header can map columns by name.
- **Column names** must be non-empty, have no surrounding spaces, and be unique. When `header=True`, they must also be writable as a header: with `quoting="none"` and no `escapechar`, a name containing `sep`, `quotechar` or a line break is a `SchemaError` at class definition. Without a header the names are never written, so the check doesn't apply.
- **Header row (`header=True`):** `write` emits it even when there are no records, and its return count excludes it. `read` treats the first non-empty row as the header; an empty file yields no records. A leading byte-order mark (`\ufeff`) on the first header cell is removed whatever the source, so caller-opened files with a BOM still match.
- **`header_match`:**
  - `"names"` (default): header cells are stripped and matched case-sensitively, in any order. A duplicate header name is a `ParseError`. A field whose column is missing from the header uses its dataclass default; with no default it's a `ParseError`. Unknown header columns are an error unless `extra_columns="ignore"`.
  - `"exact"`: the header must be exactly the field columns, in class order. `extra_columns` does not loosen the header check.
  - `"ignore"`: the first row is skipped unread; columns are positional.
- **Cell counts:** a row with fewer cells than expected is always a `ParseError` (rows are never padded). More cells are an error unless `extra_columns="ignore"`.
- **Quoting:**
  - `read` never uses `QUOTE_NONNUMERIC` (or `QUOTE_ALL`): `csv` would turn unquoted values into floats and lose `Decimal` precision. Reads use `QUOTE_MINIMAL`, or `QUOTE_NONE` for `quoting="none"`.
  - `quoting="nonnumeric"` on write leaves `int` and `Decimal` values unquoted, written exactly as formatted, never through `float`.
  - With an `escapechar`, quotes are escaped instead of doubled (`doublequote=False`).
  - `csv` runs with `strict=True`: malformed quoting is a `ParseError` (`malformed line: ...`), never a guess.
  - With `quoting="none"` and no `escapechar`, a value containing `sep`, `quotechar` or a line break is a `FormatError`.
- **Multi-line values:** quoted values may contain line breaks, on read and write. Errors report the record's first physical line number and its full raw text.
- **A one-column record with an empty value** is written as `""`, so it reads back instead of being skipped as an empty line. With `quoting="none"` it can't be written: `FormatError`.
- **`skip_blank=False`:** an empty line is a row with one empty cell, read like any other row (usually a cell-count error).

### 5.4 Reading

```python
Customer.read(source, *, encoding="utf-8-sig", errors="raise", skip_blank=True) -> RecordReader[Customer]
Customer.parse(line: str, *, line_no: int | None = None) -> Customer
```

- `source`: `str | os.PathLike | TextIO | Iterable[str]`. Paths are opened and closed by the library. File objects and iterables are not closed.
- The result is a `RecordReader[T]`: a **lazy** `Iterator[T]` that is **always** a context manager, whatever the source. Closing it (or leaving the `with` block) closes the file only if punchcard opened it from a path; for a file or iterable you passed in, closing does nothing. Use `with` to close the file on early exit:
  ```python
  with Customer.read("c.psv") as rows:
      first = next(rows)
  ```
- Line endings (`\n`, `\r\n`, `\r`) are stripped before parsing a fixed-width line. Delimited parsing uses `newline=""` as the `csv` module requires.
- Empty lines: skipped by default (`skip_blank=True`). Only lines that are **empty after removing the line ending** are skipped. Line numbers in errors still count every physical line.
  - **Fixed:** a line of spaces is a record. A record whose fields are all `None` or blank is written that way, and must read back.
  - **Delimited:** a line of spaces is a one-cell row. Empty values are written as empty cells (`||`), or as `""` for a one-column record, never as spaces, so no record is written as an empty line.
- The default read encoding is **`utf-8-sig`**, so a leading byte-order mark (common from Windows tools) is ignored. It reads BOM-less UTF-8 identically. `write` defaults to plain `utf-8` (no BOM). The BOM is only handled when punchcard opens the file from a path; a caller-supplied file uses whatever encoding the caller opened it with (except that a Delimited header's leading BOM is always removed, §5.3).

### 5.5 Writing

```python
Customer.write(dest, records: Iterable[Customer], *, encoding="utf-8", newline="\n") -> int  # rows written
Customer.format(obj: Customer) -> str   # single line, no terminator
```

- `dest`: path or writable `TextIO`.
- Fixed-width output is always exactly `length` characters (gaps filled with `Fixed.fill`).
- A value that does not fit its width raises `FormatError`. There is no silent truncation. An opt-in `Field(..., truncate=True)` may be added later; not in v1.

### 5.6 Multi-record files

```python
from punchcard import MultiRecord

ach = MultiRecord[FileHeader | BatchHeader | Detail | BatchControl | FileControl](
    discriminator=Field(
        1, 1
    ),  # Fixed: Field(start, end); Delimited: a 1-based column number, e.g. 1
    types={"1": FileHeader, "5": BatchHeader, "6": Detail, "8": BatchControl, "9": FileControl},
    on_unknown="error",  # or "skip" | "raw" (yields RawLine(line_no, text))
)

for rec in ach.read("payments.ach"):
    match rec:
        case Detail(amount=a):
            total += a
        case FileControl():
            ...

ach.write("out.ach", records)  # dispatches by type(obj)
```

- Every class in `types` must share the same layout kind (all `Fixed` or all `Delimited`). Fixed lengths may differ only if each class declares its own `length`.
- **Discriminator:** for Fixed types, `Field(start, end)`. For Delimited types, a plain `int`: the **1-based column number**, matching `column_index` in errors. Any other combination is a `SchemaError`.
- **No headers:** a file with several record types has no single header row, so a Delimited type with `header=True` is a `SchemaError` in `MultiRecord`. All Delimited types must share the same `sep`, `quotechar`, `escapechar` and `quoting`, so every line splits the same way.
- The discriminator value is read raw (stripped) and looked up in `types`. That class then parses the full line.
- **Type codes and constants:** codes must be non-empty with no surrounding spaces (the code read from a line is stripped). If a type has a `const` field exactly at the discriminator (same `start`/`end` for Fixed, same column for Delimited), its default must equal that type's code, otherwise `SchemaError` when the `MultiRecord` is created. Without this, a `MultiRecord` writes files it can't read back. The same class may appear under several codes only if it has no such `const` field.
- On write, each object is formatted by its own class. A `RawLine` is written as its text, unchanged, so unknown lines can pass through. Any other object whose exact type isn't in `types` (a subclass included) raises `FormatError`.
- `MultiRecord` has no `parse` or `format`: with `on_unknown="skip"` there is no sensible result for a single line.
- **Typing:** mypy can't infer the record type from a dict of different record classes, so write `MultiRecord[A | B | C](...)`. Records then come out typed as that union, and `match` narrows them. A type-parameter default (`[T: Record = Record]`) would make the annotation optional, but needs Python 3.13 syntax or a runtime `typing_extensions` dependency; add it when 3.13 is the minimum (§13).
- **Out of scope for v1:** structural validation (e.g. "trailer must follow details"), and grouping records into nested batches. Both are v2 ideas (§13).

## 6. Type conversion

Built-in converters, selected from the field's annotated type (after unwrapping `Optional` / `X | None`):

| Type | Read | Write | Relevant options |
|---|---|---|---|
| `str` | as-is (after strip) | as-is | `strip`, `align`, `pad` |
| `int` | `int(text)` | `str(v)` | `signed` |
| `Decimal` | exact parse | exact, fixed digits when `implied_decimals > 0` | `implied_decimals`, `signed` |
| `float` | `float(text)`; text that would be `inf` is a `ParseError` | `repr`'s shortest digits in **positional** notation, always with a decimal point (`3.0`, `0.0000001`, never `1e-07`) | `signed` |
| `bool` | membership in true/false values, ignoring case | first of `true_values` / `false_values` | `true_values`, `false_values` (bool only; non-empty, no `""`, no overlap ignoring case) |
| `date` / `datetime` / `time` | `strptime(fmt)`; ISO if no `fmt` | `strftime(fmt)`; ISO if no `fmt` | `fmt` |
| `enum.Enum` subclass | by **value** | `.value` | `signed` for int values |
| `Literal[...]` | must be one of the literals | as-is | `signed` for int values |

**Enum and `Literal` values** must be all `str` or all `int`; `bool` values, mixed kinds and empty enums are a `SchemaError`. `str` values match exactly, case included. `int` values follow the int rules (leading zeros allowed, signs per `signed=`), and count as numbers: they right-align and may be zero-padded. An int choice with a **negative value and no `signed=`** is a `SchemaError` when the class is defined: an unsigned field can't write that member, and the message suggests `signed="minus"`. Like an unsigned `int`, an unsigned int choice rejects a `-` on read.

**`float` values:** an `int` is accepted (type checkers allow an `int` where a `float` is expected) and written as a float. An `int` with no exact float value (such as `2**53 + 1`), or too large to convert at all (`10**400`), is a `FormatError`, never rounded and never an `OverflowError`.

**Number text.** Numeric fields accept ASCII digits only, plus a single `.` for `Decimal`/`float` without `implied_decimals`, and a sign only as `signed=` allows. Reject everything else that Python's own parsers would accept: Unicode digits (`"١٢"`), underscores (`"1_000"`), exponents, and inner whitespace.

**Strict dates.** After a date is parsed, it is formatted again with the same `fmt` (or ISO) and the result must equal the field text exactly, otherwise `ParseError`. Python's parsers are lenient: `strptime` reads `"2024111"` with `%Y%m%d` as 2024-11-01 (it could equally be January 11), and `date.fromisoformat` accepts `"20240101"` and week dates such as `"2024-W01-1"`. The check rejects all of these, and it guarantees `format(parse(line)) == line`. The same check applies to `datetime` and `time`. Without `fmt`, only canonical `isoformat()` text is accepted: `T` separator, seconds always present, offsets as `+05:30`. A UTC offset written as `Z` is therefore rejected, with or without `%z` (Python formats it back as `+0000`). Supporting `Z` is a v2 idea (§13); until then, document a custom converter for `Z` timestamps.

**Years.** With `%Y` in `fmt`, only years 1000–9999 are supported: `strftime` writes years below 1000 differently by platform (`"0999"` on macOS, `"999"` on Linux). ISO formatting (no `fmt`) always writes four digits.

**Null handling.** `null_values` applies **only to Optional fields** (`T | None`):

- **Optional field:** a stripped value in `null_values` reads as `None`; in a Fixed record, a field that is entirely spaces is also `None`, whatever its `pad`. On write, `None` becomes an empty field (Delimited) or **all spaces** (Fixed), **not** the `pad` character: an all-zero `pad="0"` field would read back as `0`.
- **Required `str` field:** a blank value reads as `""`. Blank text is ordinary data (empty memo, no middle initial), not an error. `null_values` is not consulted, so a literal `"NULL"` in a required `str` field reads as `"NULL"`. On write, `""` becomes an empty field or an all-`pad` field.
- **Any other required field** (`int`, `Decimal`, `date`, `bool`, …): a blank value uses the dataclass default if there is one, and is otherwise a `ParseError`. There is no sensible value to invent.

Round-trip note: for a `str | None` field, `""` and `None` both write as blank and read back as `None`. Hypothesis strategies for Optional `str` fields should generate `None` or non-blank text.

**Implied decimals.** `Decimal` fields only. `"0001234"` with `implied_decimals=2` → `Decimal("12.34")`. On write, scale exactly and raise `FormatError` if the value has more precision than allowed (no rounding). Not allowed on `float`: most decimal fractions have no exact float value (`0.29 * 100 == 28.999999999999996`), which breaks the no-rounding guarantee. Not allowed on `int`: an `int` can't hold the fraction.

**Signs.**
- `minus`: a leading `-` for negative values only; positive values have no sign. Read accepts a leading `-` or plain digits, and **rejects `+`**, so `format(parse(line)) == line` holds. This is the usual style in CSV files. In a zero-padded Fixed field the padding goes after the sign: `-0001234` and `00001234`.
- `leading` / `trailing`: an explicit `+`/`-` character occupies a position within the field width. Write **always** emits a sign, `+` included (COBOL `SIGN SEPARATE`). Read also accepts plain digits, as positive. With zero padding, a leading sign comes before the padding: `-0001234`, not `000-1234`.
- `overpunch`: the last digit carries the sign using the standard zoned-decimal mapping (`{`=+0, `A`–`I`=+1..+9, `}`=−0, `J`–`R`=−1..−9). Read accepts plain digits as positive. Write always emits the overpunch character.
- **Negative zero:** signed `Decimal` and `float` keep it (`Decimal("-0")` writes as `-0`, or `}` with overpunch). An `int` has no negative zero: `"-0"` reads as `0`.
- Unsigned fields (`signed=None`, the default for every layout) reject a sign on read and a negative value on write. The error message suggests `signed="minus"`.

**Custom converters.** Use a simple protocol:
```python
class Converter[T](Protocol):
    def parse(self, text: str) -> T: ...
    def format(self, value: T) -> str: ...
```
A converter receives the text **after** strip/null handling and returns the text **before** pad/align. Raising `ValueError` inside a converter becomes a `ParseError` / `FormatError` with full context.

- A converter is **never called with `None`**: null handling (§6) happens first.
- **Blank text follows the annotated type:** a required `str` field passes `""` to the converter; any other required field uses its default, or is a `ParseError`.
- `format` must return a `str`, otherwise `FormatError`. Exceptions other than `ValueError` propagate unchanged.
- Converter fields left-align by default. `fmt`, `implied_decimals`, `signed`, `true_values` and `false_values` can't be combined with `converter` (`SchemaError`).

**Unsupported annotation** (e.g. `list[int]`, an arbitrary class without a converter) → `SchemaError` at definition time.

## 7. Errors

```
PunchcardError                 (base)
├── SchemaError               definition-time problems
├── ParseError                read-time problems
├── FormatError               write-time problems
└── ErrorGroup                (only from errors="collect")
```

`ErrorGroup` subclasses both `PunchcardError` and the built-in `ExceptionGroup[ParseError]`, so callers can use either `except PunchcardError` or `except* ParseError`. Override `derive()` so that splitting the group (which `except*` does) keeps it an `ErrorGroup`.

`ParseError` / `FormatError` attributes: `line_no: int | None`, `field: str | None`, `columns: tuple[int, int] | None` (1-based, Fixed), `column_index: int | None` (Delimited), `raw: str | None`, `record_type: type | None`, `reason: str`. The `str()` form is a single readable line:

```
ParseError: line 1043, field 'amount' (cols 18-27): could not parse '00012A4567' as Decimal
```

If the record's `__post_init__` raises `ValueError` while parsing, it becomes a `ParseError` with the line number (and `field=None`), so validation in user code reports where the bad line is. Other exceptions propagate unchanged.

The `errors=` option on `read`:
- `"raise"` (default): raise the first error.
- `"skip"`: drop bad lines. Errors are still recorded on `iterator.errors: list[ParseError]` for inspection afterwards.
- `"collect"`: like `"skip"`, and each good record is also kept on `iterator.records`. It stays **lazy**: good records are yielded as they're read, and one `ErrorGroup` is raised when the input is exhausted, if any line failed. If the caller stops iterating early, no `ErrorGroup` is raised; `iterator.errors` still holds what was found. Document the memory cost of `records`.
- `errors` and `records` always exist, and stay empty when the mode doesn't use them.
- Problems that make the rest of the input unreadable raise in **every** mode: a Delimited header that doesn't match, or a malformed header line. After a malformed CSV record, reading continues with the next line.

## 8. Schema validation (at class definition)

`SchemaError` if any of these hold:

- **Fixed:** any field missing `start`/`end`; `start < 1`; `end < start`; two fields' ranges **overlap**; `max(end) > length` when `length` is set; `pad`/`fill` not exactly one character; `column` on a Fixed field.
- **Delimited:** any field has `start`/`end`/`align`/`pad`; an empty, space-padded or duplicate `column` name; a column name that can't be written as a header (§5.3); invalid `Delimited` options (§5.3).
- `const=True` on a field with no default.
- `implied_decimals > 0` on any type other than `Decimal` (including `int` and `float`).
- `fmt` on a non-temporal type.
- A `str` field with a non-space `pad` and `strip=True` (§5.2).
- Unsupported type annotation with no `converter`.
- A field named `parse`, `format`, `read`, `write`, or any other attribute `Record` defines.
- A `Record` subclass without `layout=`, or with something that isn't a layout.
- `slots=True` or `weakref_slot=True` as a class argument (§5.1).

The implementation may add further checks that catch definite mistakes. Each extra check needs a test and a clear message.

**Gaps** between fixed-width fields are **allowed** (filler is common in real specs). They are ignored on read and written with `Fixed.fill`. `schema_of(cls).gaps()` (§5.1) lets users and tests confirm the gaps they expect.

## 9. Package layout

```
punchcard/
  pyproject.toml            # uv_build backend; no runtime deps
  uv.lock                   # committed
  .python-version           # 3.12 (lowest supported, so dev catches compat issues)
  README.md                 # logo, NACHA worked example, delimited example; links absolute (PyPI renders it)
  RELEASING.md              # PyPI Trusted Publishing setup and release steps
  LICENSE                   # MIT
  docs/
    design.md               # this document; further docs go here, lowercase names
    example.md              # worked example incl. "Using with Pydantic", run by the test suite
    reference.md            # every option with its default, run by the test suite
  .github/workflows/        # ci.yml (tests on 3.12–3.14, lint, mypy); publish.yml (PyPI/TestPyPI)
  logo/                     # punchcard-logo.svg + make_logo.py (regenerates the SVG)
  .vscode/                  # shared editor settings: ruff format-on-save, pytest, mypy
  src/punchcard/
    __init__.py             # public re-exports only
    py.typed
    fields.py               # Field, field metadata extraction
    layouts.py              # Fixed, Delimited (options + csv dialects)
    record.py               # Record base class, schema_of, compile dispatch
    schema.py               # Schema base class; null, default and const rules shared by layouts
    fixed.py                # fixed-width schema: compile, parse, format
    delimited.py            # delimited schema: compile, parse, format, headers
    multirecord.py          # MultiRecord, RawLine
    converters/
      __init__.py           # registry + type -> converter resolution
      numeric.py            # int, Decimal, float, implied decimals, signs, overpunch
      temporal.py           # date, datetime, time
      misc.py               # str, bool, enum, Literal
    io.py                   # source/dest normalization, lazy reader, line ending handling
    errors.py
  tests/
    models.py               # record classes shared by several test files
    test_fixed_read.py
    test_fixed_write.py
    test_delimited.py
    test_multirecord.py
    test_converters.py
    test_schema_validation.py
    test_errors.py
    test_roundtrip.py       # property-based
    test_docs.py            # runs the docs' code blocks; checks links and option coverage (§10)
    test_packaging.py       # no runtime deps or extras; pydantic dev-only; distribution/import names
    typing_check.py         # assert_type checks run by mypy (§10)
    fixtures/               # small sample files incl. a synthetic NACHA-style file
```

### 9.1 Tooling (uv)

The project is managed **entirely with [uv](https://docs.astral.sh/uv/)**. Do not use pip, venv, Poetry, Hatch, or tox directly.

**Already done:** the repo was scaffolded with `uv init --lib` and targets Python 3.12. It has the `src/` layout, `py.typed`, the `uv_build` backend, and `dependencies = []`. The dev dependency group (`pytest`, `pytest-cov`, `hypothesis`, `mypy`, `ruff`) and the tool config in `pyproject.toml` are also in place. Start with `uv sync`. Add further dev tools with `uv add --dev <pkg>`.

**Everyday commands:**

| Task | Command |
|---|---|
| Create/refresh the environment | `uv sync` |
| Run tests | `uv run pytest` |
| Skip slow tests | `uv run pytest -m "not slow"` |
| Coverage | `uv run pytest --cov=punchcard --cov-report=term-missing` |
| Type check | `uv run mypy` (strict; checks `src` and `tests`) |
| Lint and format | `uv run ruff check .` and `uv run ruff format .` |
| Test on another Python | `uv run --python 3.13 pytest` |
| Build sdist and wheel | `uv build` |
| Publish | Create a GitHub release; `publish.yml` uploads via Trusted Publishing (see `RELEASING.md` in the repo root). Never run `uv publish` by hand. |

**Rules:**
- Commit `uv.lock`. CI runs `uv sync --locked` so a stale lockfile fails the build.
- Supported Pythons are **3.12–3.14**. CI (`.github/workflows/ci.yml`, already in place) runs pytest on each, plus ruff check, ruff format --check, and mypy. Locally, `uv run --python 3.X pytest` tests one version (uv downloads interpreters as needed).
- Use 3.12 typing syntax throughout: PEP 695 type parameters (`def f[T](...)`, `class C[T]`, `type Alias = ...`) instead of `TypeVar`, and `@override` on overriding methods. Ruff's `UP` rules flag the old forms.
- mypy reads its targets from `pyproject.toml` (`files = ["src", "tests"]`), so run plain `uv run mypy`.
- Configure pytest, mypy, ruff, and coverage in `pyproject.toml` (`[tool.pytest.ini_options]`, `[tool.mypy]`, `[tool.ruff]`, `[tool.coverage]`). No separate config files.
- Register the `slow` pytest marker in `pyproject.toml`.
- Set the version in `pyproject.toml` only. Bump it with `uv version --bump patch|minor|major`.

## 10. Testing requirements

- **Round-trip property tests (Hypothesis):** for generated instances of representative record classes, `parse(format(obj)) == obj`. For generated valid lines, `format(parse(line)) == line`. Keep generated dates within years 1000–9999 for `%Y` formats (§6).
- Every row of the §6 conversion table has read and write tests, including null, overflow, and sign cases.
- Regression tests: a malformed date such as `"2024111"` with `%Y%m%d` and a non-extended ISO date are `ParseError`s; a file containing a record whose line is all spaces reads back with the same record count it was written with; a UTF-8 file with a BOM reads correctly; a Delimited header with a leading BOM matches even from a caller-opened file; an unwritable header name is a `SchemaError` at class definition when `header=True`, and allowed when `header=False`.
- Null handling (§6): blank Optional field → `None`; blank required `str` → `""`; blank required non-`str` → default if present, else `ParseError`; a value in `null_values` on a required `str` is read literally.
- Overpunch: all 20 sign characters, both directions.
- Every §8 validation rule has a test that asserts `SchemaError` and checks its message.
- Error messages: snapshot-style tests for `str(ParseError)`.
- Streaming: read a generated 1M-line file and assert memory stays bounded (use `tracemalloc` and a generous threshold; mark it `slow`).
- `uv run mypy` passes (strict, over `src` and `tests`). Include a `tests/typing_check.py` that uses `assert_type` to verify: `Customer.read(...)` is a `RecordReader[Customer]` that iterates as `Customer`; `Customer.parse(...)` is a `Customer`; and the generated `__init__` is checked (a missing required argument is a type error, verified with `# type: ignore[call-arg]` under `warn_unused_ignores`).
- Docs are tested (`tests/test_docs.py`): every `python` block in `README.md`, `docs/example.md` and `docs/reference.md` runs; the README's sample text equals the file its code writes; relative links in `docs/` resolve; README links are absolute (they must work on PyPI) and point at files that exist; and `docs/reference.md` names every public option, with the list read from the code so a new option without docs fails the test.
- Packaging is tested (`tests/test_packaging.py`): no runtime dependencies and no extras; pydantic only in the dev group; distribution `pypunchcard`, import `punchcard`.
- Coverage target: ≥ 95% line coverage on `src/`.

## 11. Milestones

1. **Core fixed-width:** `Field`, `Fixed`, `Record`, `schema_of`, schema validation, str/int/Decimal/date converters, `parse`/`format`/`read`/`write`, errors with `errors="raise"`.
2. **Delimited:** `Delimited` layout, header handling, quoting via `csv`.
3. **Completeness:** remaining converters (bool, enum, Literal, float, time, datetime, signs, overpunch), custom converters, `errors="skip"|"collect"`, `MultiRecord`.
4. **Polish:** README with a NACHA-style worked example (logo from `logo/punchcard-logo.svg` at the top), docs for every option (`docs/reference.md`), and a **"Using with Pydantic"** section in `docs/example.md`. The Pydantic section shows the three patterns from §3 (validate and serialize with `TypeAdapter`, fill an app model with `from_attributes=True`, validate in `__post_init__` for line-numbered `ParseError`s). It runs as a test like the rest of the example, with Pydantic added as a **dev-only** dependency (`uv add --dev pydantic`). punchcard itself has no extras and no runtime dependencies.
   README links are absolute and point at `main`, not at a release tag. Trade-off, accepted: an old release's PyPI page links to the current docs.
   **Release is the owner's step, after the merge:** `uv version --bump minor` (0.0.1 → 0.1.0), commit and push, then follow `RELEASING.md` (TestPyPI dry run, then a GitHub release tagged `v0.1.0`). Agents do not bump the version or create releases.

Each milestone should merge with CI green: `uv run pytest`, `uv run mypy`, `uv run ruff check .`, and `uv run ruff format --check .`.

## 12. Naming

| | Name |
|---|---|
| Import name / Python package | `punchcard` (`src/punchcard/`) |
| PyPI distribution | **`pypunchcard`** (`pip install pypunchcard`) |
| GitHub repo | `croese/punchcard` |

The bare `punchcard` name on PyPI is held by a **quarantined** project with no files, so it can't be used. `pyproject.toml` sets `name = "pypunchcard"`, and `[tool.uv.build-backend] module-name = "punchcard"` tells `uv_build` to package `src/punchcard/`. Always write `import punchcard` in code and docs, and `pypunchcard` only in install instructions and PyPI URLs. In the README, make the difference from the unrelated `punchcards` project clear.

Checked 2026-12-06 with the Simple API (`/simple/<name>/`). The JSON API returns 404 for release-less projects and missed the quarantined one.

| Name | pypi.org | Note |
|---|---|---|
| `punchcard` | held (quarantined) | Optional PEP 541 request; see `RELEASING.md` |
| `punch-card` | blocked | Too similar to `punchcard` |
| `punchcard-py`, `punchcards` | taken | — |
| `pypunchcard` | **ours** | Claimed 2026-12-06 with the `v0.0.1` placeholder release |

## 13. Open questions (owner to decide; implement the stated default meanwhile)

1. Should `Fixed(on_short=...)` default to `"pad"` or `"error"`? Many real files trim trailing spaces, so **default `"pad"`**.
2. ~~Should `const` mismatches in `MultiRecord` be redundant with the discriminator?~~ **Decided:** still enforced on read, and a `const` field at the discriminator must equal its type's code when the `MultiRecord` is created (§5.6).
3. ~~Should record classes support `slots=True`?~~ **Decided: no, not in v1** (§5.1). Adding it later means giving `Record` a metaclass, which is backward compatible but stops records from mixing in classes with their own metaclass (such as `ABC`). Revisit only if users need records held in memory in bulk.

### 13.1 v2 ideas

Not in v1. Record them here as they come up.

- **Shared `Field` options through a type alias:** let `type Cents = Annotated[Decimal, Field(implied_decimals=2, align="right", pad="0")]` combine with a field's own `Field(18, 27)`, the field's options winning. Today two `Field`s in one annotation are a `SchemaError`. Workaround now: a helper function that returns a `Field`, e.g. `def cents(start, end): return Field(start, end, implied_decimals=2, align="right", pad="0")`.
- **ISO timestamps with `Z`:** accept `Z` as a UTC offset under the strict check, which needs a way to say which form to write back (e.g. a `Field` option).
- **`MultiRecord` type-parameter default:** `class MultiRecord[T: Record = Record]`, once Python 3.13 is the minimum, so the annotation becomes optional (§5.6).
- **Records as Pydantic models:** declaring a record by subclassing a Pydantic `BaseModel` instead of a dataclass, for apps built around Pydantic. A second way to define records, so only if users ask for it; v1 documents how Pydantic already works with dataclass records (§3).
- **`MultiRecord` structure:** validating record order (e.g. "trailer must follow details") and grouping records into nested batches.
