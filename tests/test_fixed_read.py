"""Reading fixed-width lines and files."""

import io
import tracemalloc
from collections.abc import Iterator
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import IO, Annotated, Any

import pytest

import punchcard.io
from models import DETAIL, DETAIL_LINE, Detail, detail_line
from punchcard import Field, Fixed, ParseError, Record, RecordReader, record

FIXTURES = Path(__file__).parent / "fixtures"


# -- parse -----------------------------------------------------------------------------


def test_parse() -> None:
    assert Detail.parse(DETAIL_LINE) == DETAIL


def test_parse_with_memo() -> None:
    assert Detail.parse(detail_line(memo="  rent")).memo == "  rent"


@pytest.mark.parametrize("ending", ["\n", "\r\n", "\r"])
def test_parse_ignores_one_line_ending(ending: str) -> None:
    assert Detail.parse(DETAIL_LINE + ending) == DETAIL


def test_short_line_is_padded_by_default() -> None:
    # Many tools trim trailing blanks; the missing memo reads as blank.
    assert Detail.parse(DETAIL_LINE.rstrip()) == DETAIL


def test_short_line_error() -> None:
    @record(Fixed(length=6, on_short="error"))
    @dataclass
    class Strict(Record):
        x: Annotated[str, Field(1, 6)]

    with pytest.raises(ParseError, match=r"^line 3: line is 4 characters, expected 6$"):
        Strict.parse("abcd", line_no=3)


def test_long_line_error_by_default() -> None:
    with pytest.raises(ParseError, match="line is 95 characters, expected 94"):
        Detail.parse(DETAIL_LINE + "X")


def test_long_line_ignore() -> None:
    @record(Fixed(length=4, on_long="ignore"))
    @dataclass
    class Lax(Record):
        x: Annotated[str, Field(1, 4)]

    assert Lax.parse("abcdefgh").x == "abcd"


def test_gaps_are_ignored_on_read() -> None:
    @record(Fixed(length=8))
    @dataclass
    class Gappy(Record):
        a: Annotated[str, Field(1, 2)]
        b: Annotated[str, Field(5, 6)]

    assert Gappy.parse("ab??cd!!") == Gappy("ab", "cd")


def test_const_mismatch() -> None:
    with pytest.raises(
        ParseError, match=r"^field 'record_type' \(cols 1-1\): expected constant '6', got '7'$"
    ):
        Detail.parse(detail_line(record_type="7"))


def test_blank_const_is_a_mismatch_not_the_default() -> None:
    with pytest.raises(ParseError, match="expected constant '6', got ' '"):
        Detail.parse(detail_line(record_type=" "))


def test_blank_non_str_const_is_a_mismatch_not_the_default() -> None:
    @record(Fixed())
    @dataclass
    class Coded(Record):
        code: Annotated[int, Field(1, 2, const=True)] = field(default_factory=lambda: 42)

    assert Coded.parse("42").code == 42
    with pytest.raises(ParseError, match="expected constant 42, got '  '"):
        Coded.parse("  ")


def test_default_factory_fills_a_blank_field() -> None:
    @record(Fixed())
    @dataclass
    class Tagged(Record):
        x: Annotated[str, Field(1, 2)]
        count: Annotated[int, Field(3, 6)] = field(default_factory=lambda: 5)

    assert Tagged.parse("ab").count == 5


def test_post_init_validation_becomes_a_parse_error() -> None:
    @record(Fixed())
    @dataclass
    class Checked(Record):
        x: Annotated[int, Field(1, 2)]

        def __post_init__(self) -> None:
            if self.x > 50:
                raise ValueError("x must be at most 50")

    with pytest.raises(
        ParseError, match=r"^line 9: Checked rejected the values: x must be at most 50$"
    ) as caught:
        Checked.parse("99", line_no=9)
    assert caught.value.raw == "99"


def test_spec_style_class_without_record_base() -> None:
    @record(Fixed())
    @dataclass
    class Bare:
        x: Annotated[str, Field(1, 2)]

    bare: Any = Bare
    assert bare.parse("ab") == Bare("ab")
    assert bare.format(Bare("ab")) == "ab"
    assert list(bare.read(["ab\n", "cd\n"])) == [Bare("ab"), Bare("cd")]


# -- read ------------------------------------------------------------------------------


def test_read_path(tmp_path: Path) -> None:
    path = tmp_path / "in.txt"
    path.write_text(f"{DETAIL_LINE}\n{DETAIL_LINE}\n")
    assert list(Detail.read(path)) == [DETAIL, DETAIL]
    assert list(Detail.read(str(path))) == [DETAIL, DETAIL]


@pytest.mark.parametrize("ending", ["\n", "\r\n", "\r"])
def test_read_path_with_any_line_ending(tmp_path: Path, ending: str) -> None:
    path = tmp_path / "in.txt"
    path.write_bytes(f"{DETAIL_LINE}{ending}{DETAIL_LINE}".encode())
    assert list(Detail.read(path)) == [DETAIL, DETAIL]


def test_read_text_file_is_left_open() -> None:
    source = io.StringIO(f"{DETAIL_LINE}\n")
    assert list(Detail.read(source)) == [DETAIL]
    assert not source.closed


def test_read_iterable_of_lines() -> None:
    assert list(Detail.read([DETAIL_LINE, DETAIL_LINE + "\n"])) == [DETAIL, DETAIL]


def test_read_with_encoding(tmp_path: Path) -> None:
    path = tmp_path / "latin1.txt"
    path.write_bytes(detail_line(name="Zoë").encode("latin-1"))
    assert next(Detail.read(path, encoding="latin-1")).name == "Zoë"


def test_blank_lines_are_skipped_and_still_counted() -> None:
    lines = ["\n", DETAIL_LINE + "\n", "   \n", detail_line(record_type="7") + "\n"]
    with pytest.raises(ParseError, match=r"^line 4, field 'record_type'"):
        list(Detail.read(lines))


def test_blank_lines_kept_with_skip_blank_false() -> None:
    with pytest.raises(ParseError, match=r"^line 1, field 'record_type'"):
        list(Detail.read(["\n", DETAIL_LINE], skip_blank=False))


def test_read_is_lazy() -> None:
    def lines() -> Iterator[str]:
        yield DETAIL_LINE
        raise AssertionError("read past the first record")

    rows = Detail.read(lines())
    assert next(rows) == DETAIL


def test_missing_file_raises_on_first_use(tmp_path: Path) -> None:
    rows = Detail.read(tmp_path / "missing.txt")
    with pytest.raises(FileNotFoundError):
        next(rows)


def test_reader_is_an_iterator_and_context_manager() -> None:
    with Detail.read([DETAIL_LINE]) as rows:
        assert isinstance(rows, RecordReader)
        assert iter(rows) is rows
        assert list(rows) == [DETAIL]


class _TrackingOpen:
    """Stands in for `open` in punchcard.io and remembers the files it opened."""

    def __init__(self) -> None:
        self.files: list[IO[str]] = []

    def __call__(self, *args: Any, **kwargs: Any) -> IO[str]:
        file: IO[str] = open(*args, **kwargs)  # noqa: SIM115
        self.files.append(file)
        return file


@pytest.fixture
def tracking_open(monkeypatch: pytest.MonkeyPatch) -> _TrackingOpen:
    tracker = _TrackingOpen()
    monkeypatch.setattr(punchcard.io, "open", tracker, raising=False)
    return tracker


@pytest.fixture
def three_lines(tmp_path: Path) -> Path:
    path = tmp_path / "in.txt"
    path.write_text(f"{DETAIL_LINE}\n" * 3)
    return path


def test_early_exit_from_with_block_closes_the_file(
    tracking_open: _TrackingOpen, three_lines: Path
) -> None:
    with Detail.read(three_lines) as rows:
        assert next(rows) == DETAIL
        assert not tracking_open.files[0].closed
    assert tracking_open.files[0].closed


def test_close_closes_the_file(tracking_open: _TrackingOpen, three_lines: Path) -> None:
    rows = Detail.read(three_lines)
    next(rows)
    rows.close()
    assert tracking_open.files[0].closed
    with pytest.raises(StopIteration):
        next(rows)


def test_exhaustion_closes_the_file(tracking_open: _TrackingOpen, three_lines: Path) -> None:
    assert len(list(Detail.read(three_lines))) == 3
    assert tracking_open.files[0].closed


def test_parse_error_closes_the_file(tracking_open: _TrackingOpen, tmp_path: Path) -> None:
    path = tmp_path / "bad.txt"
    path.write_text("not a detail line\n")
    with pytest.raises(ParseError):
        list(Detail.read(path))
    assert tracking_open.files[0].closed


def test_unsupported_errors_mode() -> None:
    bad: Any = "skip"
    with pytest.raises(ValueError, match="errors='skip' is not supported yet"):
        Detail.read([], errors=bad)


def test_binary_lines_are_rejected() -> None:
    source: Any = io.BytesIO(DETAIL_LINE.encode())
    with pytest.raises(TypeError, match="expected lines of text, got bytes"):
        list(Detail.read(source))


def test_fixture_file() -> None:
    rows = list(Detail.read(FIXTURES / "details.txt"))
    assert len(rows) == 4
    assert sum(r.amount for r in rows) == Decimal("1610.23")
    assert [r.memo for r in rows] == [None, "Invoice 2026-118", None, "Refund"]
    assert rows[2].account == "0042"


# -- streaming -------------------------------------------------------------------------


@record(Fixed(length=20))
@dataclass
class Tick(Record):
    seq: Annotated[int, Field(1, 8, pad="0")]
    price: Annotated[Decimal, Field(9, 20, implied_decimals=4, pad="0")]


@pytest.mark.slow
def test_reading_a_million_lines_uses_bounded_memory(tmp_path: Path) -> None:
    lines = 1_000_000
    path = tmp_path / "ticks.txt"
    with path.open("w") as out:
        for n in range(lines):
            out.write(f"{n:08d}{n * 7:012d}\n")
    assert path.stat().st_size > 20_000_000

    tracemalloc.start()
    try:
        count = 0
        last = None
        for tick in Tick.read(path):
            count += 1
            last = tick
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    assert count == lines
    assert last == Tick(lines - 1, Decimal((lines - 1) * 7).scaleb(-4))
    # Holding every record would take hundreds of MB; streaming needs a few KB.
    assert peak < 5_000_000, f"peak traced memory {peak:,} bytes"
