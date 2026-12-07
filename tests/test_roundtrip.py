"""Property-based round trips (§10): ``parse(format(obj)) == obj`` and
``format(parse(line)) == line`` for representative record classes.

Lines are built directly from column text, not with ``format``, so the second property
checks the formatter against an independent description of each layout.
"""

import io
import math
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from hypothesis import given
from hypothesis import strategies as st

from models import Account, Choice, Color, Customer, Detail, Gadget, Gauge, Ledger, Level

# Any character except line breaks, which cannot appear inside a line.
_CHARS = st.characters(codec="utf-8", exclude_characters="\r\n")


def text(max_size: int, *, keep_off: str = "end", blank: bool = True) -> st.SearchStrategy[str]:
    """Text that survives padding: no pad character on the padded side.

    Required ``str`` fields read blank as ``""``, so they may be blank. Pass
    ``blank=False`` for ``str | None`` fields, where ``""`` reads back as ``None``.
    """
    strategy = st.text(_CHARS, min_size=0 if blank else 1, max_size=max_size)
    if keep_off == "end":
        return strategy.filter(lambda s: not s.endswith(" "))
    return strategy.filter(lambda s: not s.startswith(" "))


def digits(size: int) -> st.SearchStrategy[str]:
    return st.text("0123456789", min_size=size, max_size=size)


# §6: with %Y in fmt, only years 1000-9999 are supported (strftime writes earlier years
# differently by platform). ISO dates, with no fmt, always have four digits: any year.
four_digit_years = st.dates(min_value=date(1000, 1, 1), max_value=date(9999, 12, 31))
any_dates = st.dates()


def cents(max_digits: int) -> st.SearchStrategy[Decimal]:
    return st.integers(0, 10**max_digits - 1).map(lambda n: Decimal(n).scaleb(-2))


# -- Detail (the design doc example) ---------------------------------------------------

details = st.builds(
    Detail,
    account=text(16),
    amount=cents(10),
    effective=four_digit_years,
    name=text(22),
    memo=st.none() | text(37, blank=False),
)


@st.composite
def detail_lines(draw: st.DrawFn) -> str:
    memo = draw(text(37))  # blank (None) or text
    return (
        "6"
        + draw(text(16)).ljust(16)
        + draw(digits(10))
        + draw(four_digit_years).strftime("%Y%m%d")
        + draw(text(22)).ljust(22)
        + memo.ljust(37)
    )


@given(details)
def test_detail_object_round_trip(obj: Detail) -> None:
    assert Detail.parse(Detail.format(obj)) == obj


@given(detail_lines())
def test_detail_line_round_trip(line: str) -> None:
    assert len(line) == 94
    assert Detail.format(Detail.parse(line)) == line


@given(st.lists(details, max_size=5))
def test_detail_file_round_trip(objs: list[Detail]) -> None:
    buffer = io.StringIO(newline="")
    assert Detail.write(buffer, objs, newline="\r\n") == len(objs)
    buffer.seek(0)
    assert list(Detail.read(buffer)) == objs


# -- Account (gaps, fill, right-aligned text, Optional zero-padded numbers) -------------

accounts = st.builds(
    Account,
    id=st.integers(0, 999_999),
    branch=text(4, keep_off="start"),
    balance=st.none() | cents(12),
    rate=st.from_regex(r"(0|[1-9][0-9]{0,3})(\.[0-9]{1,2})?", fullmatch=True).map(Decimal),
    opened=st.none() | any_dates,
)


@st.composite
def account_lines(draw: st.DrawFn) -> str:
    balance = draw(st.just(" " * 12) | digits(12))
    rate = draw(st.from_regex(r"(0|[1-9][0-9]{0,3})(\.[0-9]{1,2})?", fullmatch=True))
    opened = draw(st.just(" " * 10) | any_dates.map(date.isoformat))
    return (
        draw(digits(6))
        + "."
        + draw(text(4, keep_off="start")).rjust(4)
        + balance
        + rate.rjust(7)
        + opened
    )


@given(accounts)
def test_account_object_round_trip(obj: Account) -> None:
    assert Account.parse(Account.format(obj)) == obj


@given(account_lines())
def test_account_line_round_trip(line: str) -> None:
    assert len(line) == 40
    assert Account.format(Account.parse(line)) == line


# -- Delimited: Ledger (plain CSV, minimal quoting) and Customer (pipe, header) ----------

# Delimited text may hold separators, quotes and line breaks: quoting carries them. It
# must not have surrounding whitespace, which strip=True removes on read.
_ANY_CHARS = st.characters(codec="utf-8", exclude_characters="\x00")


def cell_text(*, blank: bool = True) -> st.SearchStrategy[str]:
    return st.text(_ANY_CHARS, min_size=0 if blank else 1, max_size=12).filter(
        lambda s: s == s.strip()
    )


def quote(cell: str, sep: str) -> str:
    """Minimal quoting, written out by hand: quote only cells that need it."""
    if any(c in cell for c in (sep, '"', "\r", "\n")):
        return '"' + cell.replace('"', '""') + '"'
    return cell


decimal_text = st.from_regex(r"(0|[1-9][0-9]{0,5})(\.[0-9]{1,3})?", fullmatch=True)
cents_text = st.from_regex(r"0|[1-9][0-9]{0,7}", fullmatch=True)

ledgers = st.builds(
    Ledger,
    ref=cell_text(),
    qty=st.integers(0, 10**9),
    amount=decimal_text.map(Decimal),
    cents=st.integers(0, 10**8).map(lambda n: Decimal(n).scaleb(-2)),
    posted=any_dates,
    memo=st.none() | cell_text(blank=False),
    batch=st.none() | st.integers(0, 999),
)


@st.composite
def ledger_lines(draw: st.DrawFn) -> str:
    cells = [
        draw(cell_text()),
        str(draw(st.integers(0, 10**9))),
        draw(decimal_text),
        draw(cents_text),
        draw(any_dates).isoformat(),
        draw(st.just("") | cell_text(blank=False)),
        draw(st.just("") | st.integers(0, 999).map(str)),
    ]
    return ",".join(quote(cell, ",") for cell in cells)


@given(ledgers)
def test_ledger_object_round_trip(obj: Ledger) -> None:
    assert Ledger.parse(Ledger.format(obj)) == obj


@given(ledger_lines())
def test_ledger_line_round_trip(line: str) -> None:
    assert Ledger.format(Ledger.parse(line)) == line


customers = st.builds(
    Customer,
    id=st.integers(0, 10**6),
    name=cell_text(),
    signup=four_digit_years,
    email=st.none() | cell_text(blank=False),
)


@given(st.lists(customers, max_size=5), st.sampled_from(["\n", "\r\n"]))
def test_customer_file_round_trip(objs: list[Customer], newline: str) -> None:
    buffer = io.StringIO(newline="")
    assert Customer.write(buffer, objs, newline=newline) == len(objs)
    buffer.seek(0)
    assert list(Customer.read(buffer)) == objs


# -- milestone 3 types: Gauge (Fixed) and Gadget (Delimited) -----------------------------


def positional(value: float) -> str:
    """A float's shortest digits (``repr``) in positional notation, always with a point.

    Written out here, independently of punchcard's formatter, from ``repr``'s mantissa
    and exponent.
    """
    mantissa, _, exponent = repr(abs(value)).partition("e")
    whole, _, fraction = mantissa.partition(".")
    figures = whole + fraction
    point = len(whole) + int(exponent or 0)
    if point <= 0:
        return "0." + "0" * -point + figures
    if point >= len(figures):
        return figures + "0" * (point - len(figures)) + ".0"
    return figures[:point] + "." + figures[point:]


def signs(value: float | int | Decimal) -> str:
    return "-" if (value < 0 or str(value).startswith("-")) else "+"


def overpunch(digits_text: str, negative: bool) -> str:
    punched = "}JKLMNOPQR" if negative else "{ABCDEFGHI"
    return digits_text[:-1] + punched[int(digits_text[-1])]


def fits(width: int) -> Callable[[float], bool]:
    return lambda f: len(positional(f)) + 1 <= width


whole_seconds = st.datetimes(min_value=datetime(1000, 1, 1)).map(lambda d: d.replace(microsecond=0))
ratios = st.floats(-1e12, 1e12, allow_nan=False).filter(fits(24))

gauges = st.builds(
    Gauge,
    lead=st.integers(-9_999_999, 9_999_999),
    trail=st.integers(-(10**8) + 1, 10**8 - 1).map(lambda n: Decimal(n).scaleb(-2)),
    punch=st.none() | st.integers(-(10**10) + 1, 10**10 - 1).map(lambda n: Decimal(n).scaleb(-3)),
    ratio=ratios,
    flag=st.booleans(),
    maybe_flag=st.none() | st.booleans(),
    color=st.sampled_from(Color),
    level=st.sampled_from(Level),
    code=st.sampled_from(["A", "BB"]),
    when=whole_seconds,
    at=st.none() | st.times(),
)


@st.composite
def gauge_lines(draw: st.DrawFn) -> str:
    lead = draw(digits(7))
    lead_sign = draw(st.sampled_from("+-")) if lead.strip("0") else "+"  # no int -0
    trail = draw(st.integers(0, 10**8 - 1))
    punch = draw(st.none() | digits(10))
    ratio = draw(ratios)
    level = draw(st.sampled_from(["001", "042", "-07"]))
    at = draw(st.none() | st.times())
    return (
        lead_sign
        + lead
        + (str(trail) + draw(st.sampled_from("+-"))).rjust(10)
        + (" " * 10 if punch is None else overpunch(punch, draw(st.booleans())))
        + (signs(ratio) + positional(ratio)).rjust(24)
        + draw(st.sampled_from("YN"))
        + draw(st.sampled_from(["Y", "N", " "]))
        + draw(st.sampled_from("RG"))
        + level
        + draw(st.sampled_from(["A ", "BB"]))
        + draw(whole_seconds).strftime("%Y%m%d%H%M%S")
        + ("" if at is None else at.isoformat()).ljust(15)
    )


@given(gauges)
def test_gauge_object_round_trip(obj: Gauge) -> None:
    assert Gauge.parse(Gauge.format(obj)) == obj


@given(gauge_lines())
def test_gauge_line_round_trip(line: str) -> None:
    assert len(line) == 89
    assert Gauge.format(Gauge.parse(line)) == line


offsets = st.integers(-23 * 60 - 59, 23 * 60 + 59).map(
    lambda minutes: timezone(timedelta(minutes=minutes))
)
gadgets = st.builds(
    Gadget,
    amount=st.decimals(
        allow_nan=False, allow_infinity=False, places=None, min_value=-(10**30), max_value=10**30
    ),
    ratio=st.floats(allow_nan=False, allow_infinity=False),
    count=st.none() | st.integers(-(10**20), 10**20),
    flag=st.booleans(),
    choice=st.sampled_from(Choice),
    num=st.sampled_from([7, 42]),
    when=st.datetimes(timezones=st.none() | offsets),
    at=st.none() | st.times(timezones=st.none() | offsets),
    delta=st.decimals(allow_nan=False, allow_infinity=False, places=None),
)


@st.composite
def gadget_lines(draw: st.DrawFn) -> str:
    amount = draw(decimal_text)
    ratio = draw(st.floats(allow_nan=False, allow_infinity=False))
    count = draw(st.none() | st.integers(0, 10**20).map(str))
    at = draw(st.none() | st.times(timezones=st.none() | offsets))
    cells = [
        draw(st.sampled_from("+-")) + amount,
        positional(ratio) + signs(ratio),
        "" if count is None else overpunch(count, draw(st.booleans()) and count.strip("0") != ""),
        draw(st.sampled_from(["yes", "no"])),
        draw(st.sampled_from(Choice)).value,
        draw(st.sampled_from(["7", "42"])),
        draw(st.datetimes(timezones=st.none() | offsets)).isoformat(),
        "" if at is None else at.isoformat(),
        draw(st.sampled_from(["", "-"])) + draw(decimal_text),
    ]
    return ",".join(quote(cell, ",") for cell in cells)


@given(gadgets)
def test_gadget_object_round_trip(obj: Gadget) -> None:
    back = Gadget.parse(Gadget.format(obj))
    assert back == obj
    assert math.copysign(1, back.ratio) == math.copysign(1, obj.ratio)  # -0.0 keeps its sign
    assert back.delta.is_signed() == obj.delta.is_signed()  # so does Decimal("-0")


@given(gadget_lines())
def test_gadget_line_round_trip(line: str) -> None:
    assert Gadget.format(Gadget.parse(line)) == line
