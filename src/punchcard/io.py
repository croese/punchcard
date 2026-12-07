"""Source and destination handling, and the lazy reader returned by ``read``."""

import os
from collections.abc import Generator, Iterable, Iterator
from contextlib import contextmanager
from types import TracebackType
from typing import Literal, Protocol, Self, override

from punchcard.errors import ErrorGroup, ParseError

type Source = str | os.PathLike[str] | Iterable[str]
"""A path (opened and closed by punchcard), an open text file, or any iterable of lines."""


class Writable(Protocol):
    """Anything with a text ``write`` method, such as an open text file."""

    def write(self, s: str, /) -> object: ...


type Dest = str | os.PathLike[str] | Writable
"""A path (opened and closed by punchcard) or an open, writable text file."""

NEWLINES = ("\n", "\r\n", "\r")


def strip_terminator(line: str) -> str:
    """Remove one trailing line ending (``\\r\\n``, ``\\n`` or ``\\r``), if present."""
    if line.endswith("\r\n"):
        return line[:-2]
    if line.endswith(("\n", "\r")):
        return line[:-1]
    return line


def iter_lines(source: Source, encoding: str) -> Generator[tuple[int, str]]:
    """Yield ``(line_no, line)`` pairs, numbered from 1. Lines keep their terminators.

    A path is opened with ``newline=""`` so that ``\\n``, ``\\r\\n`` and ``\\r`` endings
    all reach the parser untranslated, and is closed when the generator finishes or
    is closed. Other sources are iterated as they are and left open.
    """
    if isinstance(source, (str, os.PathLike)):
        with open(source, encoding=encoding, newline="") as file:
            yield from _numbered(file)
    else:
        yield from _numbered(source)


def _numbered(lines: Iterable[str]) -> Generator[tuple[int, str]]:
    for line_no, line in enumerate(lines, start=1):
        if not isinstance(line, str):
            raise TypeError(
                f"expected lines of text, got {type(line).__name__}; "
                "open the file in text mode or pass a path"
            )
        yield line_no, line


@contextmanager
def open_dest(dest: Dest, encoding: str) -> Iterator[Writable]:
    """Yield something to write to. Paths are opened here and closed afterwards."""
    if isinstance(dest, (str, os.PathLike)):
        # newline="" so the caller's chosen terminator is written exactly as given.
        with open(dest, "w", encoding=encoding, newline="") as file:
            yield file
    else:
        yield dest


type OnError = Literal["raise", "skip", "collect"]

ON_ERROR: tuple[OnError, ...] = ("raise", "skip", "collect")


class RecordReader[T](Iterator[T]):
    """The lazy iterator returned by ``read``.

    Lines are read and parsed one at a time, so memory stays constant however large
    the file (except with ``errors="collect"``, below). It is always a context manager,
    whatever the source. Leaving the ``with`` block (or calling `close`) closes the
    file only if ``read`` opened it from a path; for a file or iterable you passed in,
    closing does nothing to it. Nothing is opened until the first record is
    requested, so a missing file raises on first use.

    What a bad line does depends on ``read(errors=...)``:

    - ``"raise"`` (default): the `ParseError` is raised and reading stops.
    - ``"skip"``: the line is dropped and its error appended to `errors`.
    - ``"collect"``: like ``"skip"``, and each good record is also appended to
      `records`. When the input is exhausted, an `ErrorGroup` of every error is raised
      if there was any; stopping early (``break``, `close`) raises nothing. `records`
      keeps every record in memory, so use ``"skip"`` for files too large for that.

    Problems that make the rest of the input unreadable, such as a Delimited header
    that doesn't match, are raised whatever the mode.
    """

    errors: list[ParseError]
    """With ``errors="skip"`` or ``"collect"``: the error of every bad line so far."""
    records: list[T]
    """With ``errors="collect"``: every good record so far. Empty otherwise."""

    def __init__(self, items: Generator[T | ParseError], errors: OnError = "raise") -> None:
        self._items = items
        self._mode = errors
        self._finished = False
        self.errors = []
        self.records = []

    @override
    def __next__(self) -> T:
        while True:
            try:
                item = next(self._items)
            except StopIteration:
                if self.errors and self._mode == "collect" and not self._finished:
                    self._finished = True
                    count = len(self.errors)
                    noun = "line" if count == 1 else "lines"
                    raise ErrorGroup(f"{count} {noun} could not be read", self.errors) from None
                raise
            if not isinstance(item, ParseError):
                if self._mode == "collect":
                    self.records.append(item)
                return item
            if self._mode == "raise":
                self.close()
                raise item
            self.errors.append(item)

    @override
    def __iter__(self) -> Self:
        return self

    def close(self) -> None:
        """Stop reading. Closes the file if ``read`` opened it from a path.

        A file or iterable you passed in is left as it is: closing does nothing to it.
        With ``errors="collect"``, a reader closed early raises no `ErrorGroup`; its
        `errors` still holds what was found.
        """
        self._finished = True
        self._items.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()


def check_on_error(errors: object) -> None:
    if errors not in ON_ERROR:
        raise ValueError(f"errors must be 'raise', 'skip' or 'collect', got {errors!r}")
