"""Static typing checks, verified by ``uv run mypy`` (not collected by pytest).

The functions are never called; mypy checks that each ``assert_type`` holds.
"""

from collections.abc import Iterator
from typing import assert_type

from models import DETAIL, Detail
from punchcard import RecordReader


def read_is_typed() -> None:
    rows = Detail.read("payments.txt")
    assert_type(rows, RecordReader[Detail])
    as_iterator: Iterator[Detail] = Detail.read("payments.txt")
    assert_type(next(as_iterator), Detail)
    for row in Detail.read("payments.txt"):
        assert_type(row, Detail)
    with Detail.read("payments.txt") as managed:
        assert_type(managed, RecordReader[Detail])


def parse_format_write_are_typed() -> None:
    assert_type(Detail.parse("6..."), Detail)
    assert_type(Detail.format(DETAIL), str)
    assert_type(Detail.write("out.txt", [DETAIL]), int)
