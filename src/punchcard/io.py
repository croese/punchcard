"""Source and destination handling, and the lazy reader returned by ``read``."""

import os
from collections.abc import Generator, Iterable, Iterator
from contextlib import contextmanager
from types import TracebackType
from typing import Protocol, Self, override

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


class RecordReader[T](Iterator[T]):
    """The lazy iterator returned by ``read``.

    Lines are read and parsed one at a time, so memory stays constant however large
    the file. It is always a context manager, whatever the source. Leaving the
    ``with`` block (or calling `close`) closes the file only if ``read`` opened it
    from a path; for a file or iterable you passed in, closing does nothing to it.
    Nothing is opened until the first record is requested, so a missing file raises
    on first use.
    """

    def __init__(self, records: Generator[T]) -> None:
        self._records = records

    @override
    def __next__(self) -> T:
        return next(self._records)

    @override
    def __iter__(self) -> Self:
        return self

    def close(self) -> None:
        """Stop reading. Closes the file if ``read`` opened it from a path.

        A file or iterable you passed in is left as it is: closing does nothing to it.
        """
        self._records.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()
