"""Record layouts. Milestone 1 provides `Fixed`; `Delimited` follows in milestone 2."""

from dataclasses import dataclass
from typing import Literal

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


type Layout = Fixed
