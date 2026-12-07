"""Record layouts: `Fixed` (fixed-width) and `Delimited` (CSV, TSV, pipe, ...)."""

import csv
from dataclasses import dataclass
from functools import cache
from typing import Final, Literal

from punchcard.errors import SchemaError


@dataclass(frozen=True, slots=True)
class Fixed:
    """A fixed-width layout: every field sits at explicit 1-based, inclusive columns.

    `length` is the expected record length; when omitted it is the largest field `end`.
    `fill` is written into gaps between fields. `on_short` says what to do with a line
    shorter than `length` ("pad" treats the missing tail as spaces, since many tools
    trim trailing blanks); `on_long` says what to do with a longer one.
    """

    length: int | None = None
    fill: str = " "
    on_short: Literal["error", "pad"] = "pad"
    on_long: Literal["error", "ignore"] = "error"

    def __post_init__(self) -> None:
        if self.length is not None and (
            isinstance(self.length, bool) or not isinstance(self.length, int) or self.length < 1
        ):
            raise SchemaError(f"Fixed length must be a positive integer, got {self.length!r}")
        if not isinstance(self.fill, str) or len(self.fill) != 1:
            raise SchemaError(f"Fixed fill must be exactly one character, got {self.fill!r}")
        if self.on_short not in ("error", "pad"):
            raise SchemaError(f"Fixed on_short must be 'error' or 'pad', got {self.on_short!r}")
        if self.on_long not in ("error", "ignore"):
            raise SchemaError(f"Fixed on_long must be 'error' or 'ignore', got {self.on_long!r}")


type Quoting = Literal["minimal", "all", "nonnumeric", "none"]

_QUOTING: Final = {
    "minimal": csv.QUOTE_MINIMAL,
    "all": csv.QUOTE_ALL,
    "nonnumeric": csv.QUOTE_NONNUMERIC,
    "none": csv.QUOTE_NONE,
}


@dataclass(frozen=True, slots=True)
class Delimited:
    """A delimited layout (CSV, TSV, pipe, ...), read and written with the `csv` module.

    Columns follow the record's field order. `sep`, `quotechar`, `escapechar` and
    `quoting` describe the file's syntax. `quotechar=None` needs ``quoting="none"``.
    With an `escapechar`, quote characters inside values are escaped with it;
    otherwise they are doubled (``""``).

    `quoting` applies when writing: "minimal" quotes only values that need it, "all"
    quotes every value, "nonnumeric" quotes every value except numbers, and "none"
    never quotes (a value that would need quoting is a `FormatError` unless there is
    an `escapechar`). On read, quotes are honoured for every setting except "none".

    With `header=True`, reading expects a header row first and writing emits one.
    `header_match` says how the header is checked: "names" matches columns by name,
    in any order; "exact" requires exactly the expected names, in order; "ignore"
    skips the header row unchecked. `extra_columns` says what to do with columns
    the record doesn't define: "error" or "ignore".
    """

    sep: str = ","
    quotechar: str | None = '"'
    escapechar: str | None = None
    quoting: Quoting = "minimal"
    header: bool = False
    header_match: Literal["exact", "names", "ignore"] = "names"
    extra_columns: Literal["error", "ignore"] = "error"

    def __post_init__(self) -> None:
        # Checked here, not left to csv: its own checks differ between Python versions.
        for name in ("sep", "quotechar", "escapechar"):
            value = getattr(self, name)
            if value is None and name != "sep":
                continue
            if not isinstance(value, str) or len(value) != 1:
                raise SchemaError(f"Delimited {name} must be exactly one character, got {value!r}")
            if value in "\r\n":
                raise SchemaError(f"Delimited {name} cannot be a line break, got {value!r}")
        if self.sep in (self.quotechar, self.escapechar):
            raise SchemaError(
                f"Delimited sep {self.sep!r} must differ from quotechar and escapechar"
            )
        if self.quotechar is not None and self.quotechar == self.escapechar:
            raise SchemaError(
                f"Delimited quotechar and escapechar must differ, both are {self.quotechar!r}"
            )
        if self.quoting not in _QUOTING:
            raise SchemaError(
                "Delimited quoting must be 'minimal', 'all', 'nonnumeric' or 'none', "
                f"got {self.quoting!r}"
            )
        if self.quotechar is None and self.quoting != "none":
            raise SchemaError(
                f"Delimited quotechar=None needs quoting='none', not {self.quoting!r}"
            )
        if not isinstance(self.header, bool):
            raise SchemaError(f"Delimited header must be True or False, got {self.header!r}")
        if self.header_match not in ("exact", "names", "ignore"):
            raise SchemaError(
                "Delimited header_match must be 'exact', 'names' or 'ignore', "
                f"got {self.header_match!r}"
            )
        if self.extra_columns not in ("error", "ignore"):
            raise SchemaError(
                f"Delimited extra_columns must be 'error' or 'ignore', got {self.extra_columns!r}"
            )
        dialect(self, write=False)
        dialect(self, write=True)


@cache
def dialect(layout: Delimited, *, write: bool) -> type[csv.Dialect]:
    """The `csv.Dialect` for reading or writing `layout`.

    Reading never uses QUOTE_NONNUMERIC or QUOTE_ALL, which only matter when
    writing: csv would otherwise turn unquoted values into floats.
    """
    quoting = _QUOTING[layout.quoting]
    if not write and quoting != csv.QUOTE_NONE:
        quoting = csv.QUOTE_MINIMAL
    attrs = {
        "delimiter": layout.sep,
        "quotechar": layout.quotechar,
        "escapechar": layout.escapechar,
        "doublequote": layout.escapechar is None,
        "skipinitialspace": False,
        "lineterminator": "\r\n",  # ignored by the reader; the writer's is removed again
        "quoting": quoting,
        "strict": True,
    }
    try:
        built: type[csv.Dialect] = type("PunchcardDialect", (csv.Dialect,), attrs)
        built()  # csv.Dialect validates on instantiation
    except (csv.Error, TypeError, ValueError) as exc:  # pragma: no cover - checked above
        raise SchemaError(f"Delimited options are not valid for csv: {exc}") from exc
    return built


type Layout = Fixed | Delimited
