"""Read and write tests for every Milestone 1 row of the §6 conversion table."""

import enum
import math
import re
from dataclasses import field, replace
from datetime import UTC, date, datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Annotated, Any, Literal

import pytest

from punchcard import Delimited, Field, Fixed, FormatError, ParseError, Record

# -- str -------------------------------------------------------------------------------


class Text(Record, layout=Fixed()):
    left: Annotated[str, Field(1, 6)]
    right: Annotated[str, Field(7, 12, align="right")]
    raw: Annotated[str, Field(13, 16, strip=False)]
    maybe: Annotated[str | None, Field(17, 20)] = None
    na: Annotated[str | None, Field(21, 24, null_values=("N/A",))] = None


class TestStr:
    def test_read_strips_pad_on_the_padded_side_only(self) -> None:
        rec = Text.parse("  ab     cd xy  maybN/A ")
        assert rec.left == "  ab"
        assert rec.right == "cd "
        assert rec.raw == "xy  "
        assert rec.maybe == "mayb"
        assert rec.na is None

    def test_write_pads_and_aligns(self) -> None:
        line = Text.format(Text(left="ab", right="cd", raw="wxyz", maybe="m", na="n"))
        assert line == "ab        cdwxyzm   n   "

    def test_null_reads_as_none_for_optional(self) -> None:
        assert Text.parse("ab        cdwxyz").maybe is None

    def test_none_writes_as_spaces(self) -> None:
        assert Text.format(Text("a", "b", "cdef")) == "a          bcdef        "

    def test_blank_required_field_reads_as_empty_and_writes_as_all_pad(self) -> None:
        rec = Text.parse(" " * 12 + "wxyz")
        assert (rec.left, rec.right) == ("", "")
        assert Text.format(rec) == " " * 12 + "wxyz" + " " * 8

    def test_strip_false_keeps_blank_text(self) -> None:
        assert Text.parse("ab        cd    ").raw == "    "

    def test_pad_at_the_padded_edge_does_not_survive_a_round_trip(self) -> None:
        line = Text.format(Text(left="ab ", right=" cd", raw="x  y"))
        assert line.startswith("ab        cdx  y")
        rec = Text.parse(line)
        assert (rec.left, rec.right, rec.raw) == ("ab", "cd", "x  y")

    def test_zero_padded_text_with_strip_false_keeps_the_raw_text(self) -> None:
        class Code(Record, layout=Fixed()):
            code: Annotated[str, Field(1, 6, align="right", pad="0", strip=False)]

        assert Code.parse("000012").code == "000012"
        assert Code.format(Code("12")) == "000012"
        assert Code.format(Code("0012")) == "000012"

    def test_overflow_is_a_format_error(self) -> None:
        with pytest.raises(FormatError, match="'abcdefg' is 7 characters, field width is 6"):
            Text.format(Text(left="abcdefg", right="", raw="    "))

    @pytest.mark.parametrize("value", ["a\nb", "a\rb"])
    def test_line_break_is_a_format_error(self, value: str) -> None:
        with pytest.raises(FormatError, match="contains a line break"):
            Text.format(Text(left=value, right="", raw="    "))

    def test_wrong_type_is_a_format_error(self) -> None:
        bad: Any = 12
        with pytest.raises(FormatError, match="expected str, got int 12"):
            Text.format(Text(left=bad, right="", raw="    "))

    def test_none_in_required_field_is_a_format_error(self) -> None:
        bad: Any = None
        with pytest.raises(FormatError, match="None in a field that is not Optional"):
            Text.format(Text(left=bad, right="", raw="    "))


# -- int -------------------------------------------------------------------------------


class Ints(Record, layout=Fixed()):
    spaced: Annotated[int, Field(1, 4)]
    zeroed: Annotated[int, Field(5, 8, pad="0")]
    maybe: Annotated[int | None, Field(9, 12, pad="0")] = None
    left: Annotated[int, Field(13, 16, align="left")] = 7


class TestInt:
    def test_read(self) -> None:
        assert Ints.parse("  420042001299  ") == Ints(42, 42, 12, 99)

    def test_all_zero_field_is_zero_not_blank(self) -> None:
        assert Ints.parse("   000000000").zeroed == 0
        assert Ints.parse("   000000000").maybe == 0

    def test_write(self) -> None:
        assert Ints.format(Ints(42, 42, 12, 99)) == "  420042001299  "
        assert Ints.format(Ints(0, 0, 0, 0)) == "   0000000000   "

    def test_none_in_zero_padded_field_writes_blanks_and_reads_back(self) -> None:
        line = Ints.format(Ints(1, 2, None))
        assert line == "   10002    7   "
        assert Ints.parse(line).maybe is None

    def test_blank_field_with_default_uses_default(self) -> None:
        assert Ints.parse("   10002        ").left == 7

    @pytest.mark.parametrize("text", [" 1 2", "1_00", "  ١٢", " 0x1", " 1.0"])
    def test_rejects_non_digits(self, text: str) -> None:
        with pytest.raises(ParseError, match=rf"could not parse {re.escape(repr(text))} as int$"):
            Ints.parse(text + "0000")

    def test_rejects_negative_on_write(self) -> None:
        with pytest.raises(FormatError, match="negative value -1 in an unsigned field"):
            Ints.format(Ints(-1, 0))

    def test_overflow(self) -> None:
        with pytest.raises(FormatError, match=r"field 'zeroed' \(cols 5-8\): '12345' is 5"):
            Ints.format(Ints(1, 12345))

    @pytest.mark.parametrize("value", [True, 1.0, "1", Decimal(1)])
    def test_rejects_other_types(self, value: Any) -> None:
        with pytest.raises(FormatError, match=r"expected int, got"):
            Ints.format(Ints(value, 0))


# -- Decimal ---------------------------------------------------------------------------


class Money(Record, layout=Fixed()):
    plain: Annotated[Decimal, Field(1, 8)]
    cents: Annotated[Decimal, Field(9, 16, implied_decimals=2, pad="0")]
    maybe: Annotated[Decimal | None, Field(17, 20, implied_decimals=3)] = None


class TestDecimal:
    def test_read(self) -> None:
        rec = Money.parse("    1.50000012341234")
        assert rec == Money(Decimal("1.50"), Decimal("12.34"), Decimal("1.234"))
        assert str(rec.plain) == "1.50"
        assert str(rec.cents) == "12.34"

    def test_write(self) -> None:
        assert Money.format(Money(Decimal("1.50"), Decimal("12.3"))) == "    1.5000001230    "

    def test_write_exponent_form_as_plain_digits(self) -> None:
        line = Money.format(Money(Decimal("1E+2"), Decimal("1E+2")))
        assert line == "     10000010000    "

    def test_negative_zero_writes_without_sign(self) -> None:
        assert Money.format(Money(Decimal("-0"), Decimal("-0.00"))).startswith("       000000000")

    def test_implied_decimals_are_exact_beyond_context_precision(self) -> None:
        class Wide(Record, layout=Fixed()):
            amount: Annotated[Decimal, Field(1, 40, implied_decimals=4, pad="0")]

        line = "1234567890123456789012345678901234567891"
        value = Wide.parse(line).amount
        assert value == Decimal("123456789012345678901234567890123456.7891")
        assert Wide.format(Wide(value)) == line

    def test_too_much_precision_is_a_format_error_not_rounding(self) -> None:
        with pytest.raises(FormatError, match=r"1.234 has more than 2 decimal places"):
            Money.format(Money(Decimal(1), Decimal("1.234")))

    @pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity", "sNaN"])
    def test_non_finite_is_a_format_error(self, value: str) -> None:
        with pytest.raises(FormatError, match="is not a finite number"):
            Money.format(Money(Decimal(value), Decimal(0)))

    def test_negative_is_a_format_error(self) -> None:
        with pytest.raises(FormatError, match=r"negative value -0\.01 in an unsigned field"):
            Money.format(Money(Decimal(0), Decimal("-0.01")))

    @pytest.mark.parametrize("text", ["    1e5", "      1.", "     .5", "  1.5-", "NaN"])
    def test_rejects_non_decimal_text(self, text: str) -> None:
        with pytest.raises(ParseError, match=r"as Decimal$"):
            Money.parse(text.rjust(8) + "00000000")

    def test_implied_decimal_field_rejects_a_decimal_point(self) -> None:
        with pytest.raises(ParseError, match=r"field 'cents'.*could not parse '00012.34'"):
            Money.parse("       1" + "00012.34")

    def test_null_and_none(self) -> None:
        assert Money.parse("       100000000").maybe is None
        assert Money.format(Money(Decimal(1), Decimal(0))).endswith("    ")

    def test_overflow(self) -> None:
        with pytest.raises(FormatError, match="'1000000000' is 10 characters, field width is 8"):
            Money.format(Money(Decimal(1), Decimal("10000000.00")))

    @pytest.mark.parametrize("value", [1, 1.5, "1"])
    def test_rejects_other_types(self, value: Any) -> None:
        with pytest.raises(FormatError, match="expected Decimal, got"):
            Money.format(Money(value, Decimal(0)))


# -- date ------------------------------------------------------------------------------


class Dates(Record, layout=Fixed()):
    iso: Annotated[date, Field(1, 10)]
    compact: Annotated[date, Field(11, 18, fmt="%Y%m%d")]
    maybe: Annotated[date | None, Field(19, 26, fmt="%m%d%Y")] = None
    listed: list[date] = field(default_factory=list, init=False)


class TestDate:
    def test_read(self) -> None:
        rec = Dates.parse("2026-12-062027010212312028")
        assert (rec.iso, rec.compact, rec.maybe) == (
            date(2026, 12, 6),
            date(2027, 1, 2),
            date(2028, 12, 31),
        )

    def test_write(self) -> None:
        line = Dates.format(Dates(date(2026, 12, 6), date(2027, 1, 2), date(2028, 12, 31)))
        assert line == "2026-12-062027010212312028"

    def test_null_and_none(self) -> None:
        assert Dates.parse("2026-12-0620270102").maybe is None
        assert Dates.format(Dates(date(2026, 12, 6), date(2027, 1, 2))).endswith(" " * 8)

    @pytest.mark.parametrize(
        ("line", "message"),
        [
            (
                "2026-13-0120270102",
                r"field 'iso' \(cols 1-10\): could not parse '2026-13-01' as date: "
                r"expected an ISO date \(YYYY-MM-DD\)",
            ),
            (
                "2026-12-0620271302",
                r"field 'compact' \(cols 11-18\): could not parse '20271302' as date: "
                r"expected format '%Y%m%d'",
            ),
        ],
    )
    def test_invalid(self, line: str, message: str) -> None:
        with pytest.raises(ParseError, match=message):
            Dates.parse(line)

    @pytest.mark.parametrize(
        ("line", "field", "raw", "expected"),
        [
            # §10 regressions: Python's parsers accept these; strict dates do not.
            ("2026-12-062024111 ", "compact", "2024111 ", "format '%Y%m%d'"),
            ("20240101  20270102", "iso", "20240101  ", r"an ISO date \(YYYY-MM-DD\)"),
            ("2024-W01-120270102", "iso", "2024-W01-1", r"an ISO date \(YYYY-MM-DD\)"),
        ],
    )
    def test_lenient_dates_are_rejected(
        self, line: str, field: str, raw: str, expected: str
    ) -> None:
        with pytest.raises(
            ParseError,
            match=rf"field '{field}' .*could not parse '{raw}' as date: expected {expected}$",
        ):
            Dates.parse(line)

    def test_strict_check_uses_the_fields_own_format(self) -> None:
        class Loose(Record, layout=Fixed()):
            when: Annotated[date, Field(1, 8, fmt="%d%m%Y")]

        assert Loose.parse("06122026").when == date(2026, 12, 6)
        with pytest.raises(ParseError, match="expected format '%d%m%Y'"):
            Loose.parse("6122026 ")

    def test_datetime_is_rejected_on_write(self) -> None:
        moment: Any = datetime(2026, 12, 6, 9, 30)
        with pytest.raises(FormatError, match="expected date, got datetime"):
            Dates.format(Dates(moment, date(2026, 12, 6)))

    def test_overflow(self) -> None:
        class Short(Record, layout=Fixed()):
            when: Annotated[date, Field(1, 8, fmt="%Y-%m-%d")]

        with pytest.raises(FormatError, match="'2026-12-06' is 10 characters, field width is 8"):
            Short.format(Short(date(2026, 12, 6)))


# -- null handling (§6) ----------------------------------------------------------------


class Nulls(Record, layout=Fixed()):
    text: Annotated[str, Field(1, 4, null_values=("NULL",))]
    maybe_text: Annotated[str | None, Field(5, 8, null_values=("", "NULL"))]
    maybe_int: Annotated[int | None, Field(9, 12)]
    maybe_date: Annotated[date | None, Field(13, 22)]
    number: Annotated[int, Field(23, 26)] = 0
    amount: Annotated[Decimal, Field(27, 30, implied_decimals=2)] = Decimal("9.99")
    when: Annotated[date, Field(31, 40)] = date(2000, 1, 1)


NULLS_FILLED = "abcdefgh  12" + "2026-12-06" + "   1" + "1234" + "2027-01-02"


class TestNullHandling:
    def test_blank_optional_fields_read_as_none(self) -> None:
        rec = Nulls.parse(" " * 40)
        assert (rec.maybe_text, rec.maybe_int, rec.maybe_date) == (None, None, None)

    def test_null_value_in_optional_field_reads_as_none(self) -> None:
        assert Nulls.parse("    NULL").maybe_text is None

    def test_blank_required_str_reads_as_empty(self) -> None:
        assert Nulls.parse(" " * 40).text == ""

    def test_null_value_in_required_str_is_read_literally(self) -> None:
        assert Nulls.parse("NULL").text == "NULL"

    def test_blank_required_non_str_uses_the_default(self) -> None:
        rec = Nulls.parse(" " * 40)
        assert (rec.number, rec.amount, rec.when) == (0, Decimal("9.99"), date(2000, 1, 1))

    def test_non_blank_values_are_read(self) -> None:
        assert Nulls.parse(NULLS_FILLED) == Nulls(
            "abcd", "efgh", 12, date(2026, 12, 6), 1, Decimal("12.34"), date(2027, 1, 2)
        )

    @pytest.mark.parametrize(
        ("tp", "line"),
        [(int, "    "), (Decimal, "    "), (date, " " * 10)],
    )
    def test_blank_required_non_str_without_default_is_a_parse_error(
        self, tp: type, line: str
    ) -> None:
        class Required(Record, layout=Fixed()):
            x: Annotated[tp, Field(1, len(line))]  # type: ignore[valid-type]

        with pytest.raises(
            ParseError,
            match=re.escape(
                f"field 'x' (cols 1-{len(line)}): no value in {line!r} "
                "and the field is required (not Optional, no default)"
            ),
        ):
            Required.parse(line)

    def test_null_values_are_ignored_by_required_non_str_fields(self) -> None:
        class Counted(Record, layout=Fixed()):
            n: Annotated[int, Field(1, 4, null_values=("N/A",))] = 0

        with pytest.raises(ParseError, match=r"could not parse ' N/A' as int"):
            Counted.parse(" N/A")
        assert Counted.parse("    ").n == 0

    def test_all_space_optional_field_is_none_whatever_the_pad_or_null_values(self) -> None:
        class Starred(Record, layout=Fixed()):
            text: Annotated[str | None, Field(1, 4, pad="*", strip=False, null_values=("N/A",))]
            n: Annotated[int | None, Field(5, 8, pad="0", null_values=("N/A",))]

        assert Starred.parse(" " * 8) == Starred(None, None)
        assert Starred.format(Starred(None, None)) == " " * 8

    def test_blank_optional_field_not_in_null_values_follows_the_required_rules(self) -> None:
        # "****" strips to blank but is not all spaces, and "" is not a null value here.
        class Starred(Record, layout=Fixed()):
            n: Annotated[int | None, Field(1, 4, pad="*", null_values=("N/A",))] = 7
            text: Annotated[str | None, Field(5, 8, pad="*", strip=False, null_values=("N/A",))] = (
                None
            )

        assert Starred.parse("********") == Starred(7, "****")
        assert Starred.parse("*N/AN/A*") == Starred(None, "N/A*")


# -- signs (int, Decimal, float) ---------------------------------------------------------


class Signed(Record, layout=Fixed()):
    lead: Annotated[int, Field(1, 6, signed="leading")]
    lead0: Annotated[int, Field(7, 12, signed="leading", pad="0")]
    trail: Annotated[Decimal, Field(13, 18, signed="trailing", implied_decimals=2)]
    trail0: Annotated[Decimal, Field(19, 24, signed="trailing", implied_decimals=2, pad="0")]
    punch: Annotated[Decimal, Field(25, 30, signed="overpunch", implied_decimals=2, pad="0")]
    left: Annotated[int, Field(31, 36, signed="leading", align="left")]


SIGNED = Signed(-42, -42, Decimal("-1.5"), Decimal("-1.5"), Decimal("-12.34"), -7)
SIGNED_LINE = "   -42-00042  150-00150-00123M-7    "


class TestSigned:
    def test_write_negative(self) -> None:
        assert Signed.format(SIGNED) == SIGNED_LINE

    def test_write_always_emits_the_sign(self) -> None:
        rec = Signed(42, 42, Decimal("1.5"), Decimal("1.5"), Decimal("12.34"), 7)
        assert Signed.format(rec) == "   +42+00042  150+00150+00123D+7    "

    def test_read(self) -> None:
        assert Signed.parse(SIGNED_LINE) == SIGNED

    def test_read_accepts_unsigned_digits_as_positive(self) -> None:
        rec = Signed.parse("    42000042   150000150001234" + "7".ljust(6))
        assert rec == Signed(42, 42, Decimal("1.5"), Decimal("1.5"), Decimal("12.34"), 7)

    @pytest.mark.parametrize(
        ("start", "text"),
        [
            (1, "  4-42"),  # sign inside the digits
            (1, "  --42"),  # two signs
            (1, "   42-"),  # trailing sign on a leading field
            (1, "     -"),  # a sign and no digits
            (13, "  -150"),  # leading sign on a trailing field
            (13, " +150-"),  # both
            (25, "0012M3"),  # overpunch not on the last digit
            (25, "-00123"),  # a separate sign on an overpunch field
        ],
    )
    def test_misplaced_signs_are_rejected(self, start: int, text: str) -> None:
        line = SIGNED_LINE[: start - 1] + text + SIGNED_LINE[start + 5 :]
        with pytest.raises(ParseError, match=f"could not parse {re.escape(repr(text))}"):
            Signed.parse(line)

    @pytest.mark.parametrize(
        ("text", "hint"), [("  -5", "minus"), ("-  5", "minus"), ("  +5", "leading")]
    )
    def test_unsigned_fields_reject_a_sign_on_read(self, text: str, hint: str) -> None:
        message = (
            f"could not parse {text!r} as int: a sign in an unsigned field "
            f'(set signed="{hint}" to allow it)'
        )
        with pytest.raises(ParseError, match=f"{re.escape(message)}$"):
            Ints.parse(text + "0000")

    def test_unsigned_error_on_write_suggests_minus(self) -> None:
        with pytest.raises(
            FormatError,
            match=re.escape(
                'negative value -1 in an unsigned field (set signed="minus" to allow it)'
            ),
        ):
            Ints.format(Ints(-1, 0))

    def test_the_sign_counts_toward_the_width(self) -> None:
        with pytest.raises(
            FormatError,
            match=r"^field 'lead' \(cols 1-6\): '-123456' is 7 characters, field width is 6$",
        ):
            Signed.format(replace(SIGNED, lead=-123456))
        assert Signed.format(replace(SIGNED, lead=-12345)).startswith("-12345")

    def test_negative_zero_keeps_its_sign_for_decimal(self) -> None:
        rec = replace(SIGNED, trail=Decimal("-0"), punch=Decimal("-0.00"))
        line = Signed.format(rec)
        assert line[12:18] == "    0-"
        assert line[24:30] == "00000}"
        back = Signed.parse(line)
        assert back.trail.is_signed() and back.punch.is_signed()

    def test_int_has_no_negative_zero(self) -> None:
        rec = Signed.parse("    -0" + SIGNED_LINE[6:])
        assert rec.lead == 0
        assert Signed.format(rec).startswith("    +0")


class Minus(Record, layout=Fixed()):
    n: Annotated[int, Field(1, 6, signed="minus")]
    zeroed: Annotated[int, Field(7, 14, signed="minus", pad="0")]
    cents: Annotated[Decimal, Field(15, 22, signed="minus", implied_decimals=2, pad="0")]
    ratio: Annotated[float | None, Field(23, 30, signed="minus")] = None


class TestMinus:
    """signed="minus": "-" for negatives only, the usual CSV style (§6)."""

    @pytest.mark.parametrize(
        ("rec", "line"),
        [
            (Minus(-42, -1234, Decimal("-12.34"), -0.5), "   -42-0001234-0001234    -0.5"),
            (Minus(42, 1234, Decimal("12.34"), 0.5), "    420000123400001234     0.5"),
            (Minus(0, 0, Decimal("0.00")), "     00000000000000000        "),
        ],
    )
    def test_round_trip(self, rec: Minus, line: str) -> None:
        assert Minus.format(rec) == line
        assert Minus.parse(line) == rec

    @pytest.mark.parametrize(
        "text", ["    +5", "+00005", "-+0005", "  --5 ", "    5-", "  - 5 ", "     -"]
    )
    def test_rejects_a_plus_and_misplaced_signs(self, text: str) -> None:
        line = text + Minus.format(Minus(1, 1, Decimal(1)))[6:]
        with pytest.raises(ParseError, match=f"could not parse {re.escape(repr(text))} as int"):
            Minus.parse(line)

    def test_plus_error_says_why(self) -> None:
        with pytest.raises(
            ParseError,
            match=re.escape(
                'could not parse \'    +5\' as int: a "+" sign, but signed="minus" writes '
                "positive numbers unsigned"
            ),
        ):
            Minus.parse("    +5" + "0" * 16)

    def test_negative_zero_decimal_keeps_its_sign(self) -> None:
        rec = Minus(0, 0, Decimal("-0.00"), -0.0)
        line = Minus.format(rec)
        assert line[14:] == "-0000000    -0.0"
        back = Minus.parse(line)
        assert back.cents.is_signed()
        assert back.ratio is not None and math.copysign(1, back.ratio) < 0

    def test_int_has_no_negative_zero(self) -> None:
        rec = Minus.parse("    -0" + "0" * 16)
        assert rec.n == 0
        assert Minus.format(rec).startswith("     0")

    def test_delimited(self) -> None:
        class Row(Record, layout=Delimited()):
            n: Annotated[int, Field(signed="minus")]
            x: Annotated[Decimal, Field(signed="minus")]

        assert Row.format(Row(-5, Decimal("2.50"))) == "-5,2.50"
        assert Row.parse("-5,2.50") == Row(-5, Decimal("2.50"))
        with pytest.raises(ParseError, match=r"could not parse '\+5' as int"):
            Row.parse("+5,1")

    def test_int_choices(self) -> None:
        class Delta(enum.IntEnum):
            DOWN = -1
            UP = 1

        class Moves(Record, layout=Fixed()):
            d: Annotated[Delta, Field(1, 3, signed="minus", pad="0")]
            lit: Annotated[Literal[-7, 7], Field(4, 6, signed="minus")]

        assert Moves.format(Moves(Delta.DOWN, -7)) == "-01 -7"
        assert Moves.format(Moves(Delta.UP, 7)) == "001  7"
        assert Moves.parse("-01 -7") == Moves(Delta.DOWN, -7)
        with pytest.raises(ParseError, match=r"could not parse '\+01' as Delta"):
            Moves.parse("+01  7")


class TestOverpunch:
    class Punched(Record, layout=Fixed()):
        n: Annotated[int, Field(1, 3, signed="overpunch", pad="0")]

    POSITIVE = "{ABCDEFGHI"
    NEGATIVE = "}JKLMNOPQR"

    @pytest.mark.parametrize("digit", range(10))
    def test_positive(self, digit: int) -> None:
        line = "12" + self.POSITIVE[digit]
        assert self.Punched.parse(line).n == 120 + digit
        assert self.Punched.format(self.Punched(120 + digit)) == line

    @pytest.mark.parametrize("digit", range(10))
    def test_negative(self, digit: int) -> None:
        line = "12" + self.NEGATIVE[digit]
        assert self.Punched.parse(line).n == -(120 + digit)
        assert self.Punched.format(self.Punched(-(120 + digit))) == line

    def test_plain_last_digit_reads_as_positive(self) -> None:
        assert self.Punched.parse("123").n == 123

    def test_negative_zero_reads_as_zero_for_int(self) -> None:
        assert self.Punched.parse("00}").n == 0
        assert self.Punched.format(self.Punched(0)) == "00{"

    def test_a_lone_overpunch_is_a_digit(self) -> None:
        assert self.Punched.parse("  {").n == 0
        assert self.Punched.parse("  R").n == -9

    @pytest.mark.parametrize("line", ["12S", "1{2", "12a", "{12"])
    def test_invalid(self, line: str) -> None:
        with pytest.raises(ParseError, match=f"could not parse {line!r} as int"):
            self.Punched.parse(line)


# -- float -------------------------------------------------------------------------------


class Floats(Record, layout=Fixed()):
    x: Annotated[float, Field(1, 12)]
    signed: Annotated[float, Field(13, 24, signed="leading")]
    maybe: Annotated[float | None, Field(25, 30)] = None


class TestFloat:
    @pytest.mark.parametrize(
        ("value", "text"),
        [
            (1.5, "1.5"),
            (3.0, "3.0"),
            (0.1, "0.1"),
            (1e-7, "0.0000001"),
            (1e16, "10000000000000000.0"),
            (123456.789, "123456.789"),
        ],
    )
    def test_shortest_positional_text(self, value: float, text: str) -> None:
        class Wide(Record, layout=Delimited()):
            x: float

        assert Wide.format(Wide(value)) == text
        assert Wide.parse(text).x == value

    def test_read_and_write(self) -> None:
        rec = Floats(2.5, -0.25, None)
        line = Floats.format(rec)
        assert line == "         2.5       -0.25      "
        assert Floats.parse(line) == rec

    @pytest.mark.parametrize(
        "text", ["1e5", "1_0", "inf", "nan", ".5", "5.", "1.2.3", "\u0661"]
    )  # the last: an Arabic-Indic digit
    def test_rejects_non_decimal_text(self, text: str) -> None:
        with pytest.raises(ParseError, match=f"could not parse {text.rjust(12)!r} as float"):
            Floats.parse(text.rjust(12) + "0.0".rjust(12))

    def test_too_large(self) -> None:
        class Wide(Record, layout=Delimited()):
            x: float

        with pytest.raises(ParseError, match="as float: too large for a float"):
            Wide.parse("9" * 400)

    @pytest.mark.parametrize("value", [math.inf, -math.inf, math.nan])
    def test_non_finite_is_a_format_error(self, value: float) -> None:
        with pytest.raises(FormatError, match="is not a finite number"):
            Floats.format(Floats(value, 0.0))

    def test_negative_in_unsigned_field(self) -> None:
        with pytest.raises(FormatError, match=r"negative value -1\.5 in an unsigned field"):
            Floats.format(Floats(-1.5, 0.0))
        assert Floats.format(Floats(-0.0, -0.0)).startswith("         0.0        -0.0")

    @pytest.mark.parametrize("value", [Decimal("1.5"), True, "1.5"])
    def test_rejects_other_types(self, value: Any) -> None:
        with pytest.raises(FormatError, match=f"expected float, got {type(value).__name__}"):
            Floats.format(Floats(value, 0.0))

    def test_an_int_is_written_as_a_float(self) -> None:
        # Type checkers allow an int where a float is expected, so it is accepted.
        line = Floats.format(Floats(3, -2))
        assert line.startswith("         3.0        -2.0")
        assert Floats.parse(line) == Floats(3.0, -2.0)

    def test_an_int_with_no_exact_float_value(self) -> None:
        with pytest.raises(FormatError, match=r"9007199254740993 has no exact float value"):
            Floats.format(Floats(2**53 + 1, 0.0))

    @pytest.mark.parametrize(
        "value", [10**400, -(10**400), 10**5000], ids=["1e400", "-1e400", "1e5000"]
    )  # 10**5000 has too many digits to print
    def test_an_int_too_large_for_a_float_is_a_format_error(self, value: int) -> None:
        # Regression: float(10**400) raises OverflowError, which escaped unwrapped.
        with pytest.raises(
            FormatError,
            match=r"^field 'x' \(cols 1-12\): int too large for a float \(no rounding\)$",
        ) as caught:
            Floats.format(Floats(value, 0.0))
        assert caught.value.__cause__ is not None


# -- bool --------------------------------------------------------------------------------


class Flags(Record, layout=Fixed()):
    yn: Annotated[bool, Field(1, 1)]
    custom: Annotated[bool, Field(2, 4, true_values=("YES", "Y"), false_values=("NO",))]
    maybe: Annotated[bool | None, Field(5, 5)] = None
    default: Annotated[bool, Field(6, 6)] = False


class TestBool:
    @pytest.mark.parametrize("text", ["Y", "y", "1", "T", "t"])
    def test_true_values_ignore_case(self, text: str) -> None:
        assert Flags.parse(text + "YES  ").yn is True

    @pytest.mark.parametrize("text", ["N", "n", "0", "F", "f"])
    def test_false_values_ignore_case(self, text: str) -> None:
        assert Flags.parse(text + "no   ").yn is False

    def test_multi_character_values(self) -> None:
        class Words(Record, layout=Delimited()):
            flag: bool

        assert Words.parse("true").flag is True
        assert Words.parse("False").flag is False

    def test_write_uses_the_first_value(self) -> None:
        assert Flags.format(Flags(True, True, None)) == "YYES N"
        assert Flags.format(Flags(False, False, False, True)) == "NNO NY"

    def test_null_and_default(self) -> None:
        rec = Flags.parse("Yy    ")
        assert (rec.maybe, rec.default) == (None, False)

    def test_invalid(self) -> None:
        with pytest.raises(
            ParseError,
            match=re.escape(
                "field 'yn' (cols 1-1): could not parse 'X' as bool: expected one of "
                "'Y', '1', 'T', 'TRUE', 'N', '0', 'F', 'FALSE' (any case)"
            ),
        ):
            Flags.parse("XYES  ")

    def test_blank_required_bool_without_default(self) -> None:
        with pytest.raises(
            ParseError, match=r"field 'yn'.*no value in ' ' and the field is required"
        ):
            Flags.parse(" YES  ")

    @pytest.mark.parametrize("value", [1, "Y", None])
    def test_rejects_other_types(self, value: Any) -> None:
        with pytest.raises(FormatError, match="field 'yn'"):
            Flags.format(Flags(value, True))

    def test_overflow(self) -> None:
        class Narrow(Record, layout=Fixed()):
            flag: Annotated[bool, Field(1, 1, true_values=("YES",), false_values=("NO",))]

        with pytest.raises(FormatError, match="'YES' is 3 characters, field width is 1"):
            Narrow.format(Narrow(True))


# -- enum and Literal --------------------------------------------------------------------


class Color(enum.StrEnum):
    RED = "R"
    GREEN = "G"


class Level(enum.IntEnum):
    LOW = 1
    HIGH = 12
    BELOW = -3


class Plain(enum.Enum):  # not a str/int subclass; values decide
    ON = "on"
    OFF = "off"


class Choices(Record, layout=Fixed()):
    color: Annotated[Color, Field(1, 1)]
    level: Annotated[Level, Field(2, 4, pad="0", signed="minus")]
    plain: Annotated[Plain, Field(5, 7)]
    code: Annotated[Literal["A", "BB"], Field(8, 9)]
    num: Annotated[Literal[7, 42], Field(10, 12)]
    maybe: Annotated[Color | None, Field(13, 13)] = None


CHOICES = Choices(Color.GREEN, Level.LOW, Plain.OFF, "BB", 42)
CHOICES_LINE = "G001offBB 42 "


class TestChoices:
    def test_read(self) -> None:
        rec = Choices.parse(CHOICES_LINE)
        assert rec == CHOICES
        assert type(rec.color) is Color and type(rec.level) is Level

    def test_write(self) -> None:
        assert Choices.format(CHOICES) == CHOICES_LINE

    def test_int_choices_are_numeric(self) -> None:
        # Right-aligned, zero-padded, and leading zeros read as the same value.
        assert Choices.parse("R012on A  07 ").num == 7
        assert Choices.format(replace(CHOICES, level=Level.HIGH)).startswith("G012")

    def test_negative_int_value(self) -> None:
        line = Choices.format(replace(CHOICES, level=Level.BELOW))
        assert line.startswith("G-03")
        assert Choices.parse(line).level is Level.BELOW

    @pytest.mark.parametrize(
        ("line", "message"),
        [
            (
                "X001offBB 42 ",
                "field 'color' (cols 1-1): could not parse 'X' as Color: expected one of 'R', 'G'",
            ),
            ("r001offBB 42 ", "could not parse 'r' as Color"),
            (
                "G002offBB 42 ",
                "field 'level' (cols 2-4): could not parse '002' as Level: "
                "expected one of 1, 12, -3",
            ),
            ("G0x1offBB 42 ", "could not parse '0x1' as Level"),
            ("G001ON BB 42 ", "could not parse 'ON ' as Plain: expected one of 'on', 'off'"),
            (
                "G001offC  42 ",
                "field 'code' (cols 8-9): could not parse 'C ' as "
                "Literal['A', 'BB']: expected one of 'A', 'BB'",
            ),
            ("G001offBB 43 ", "could not parse ' 43' as Literal[7, 42]"),
        ],
    )
    def test_invalid(self, line: str, message: str) -> None:
        with pytest.raises(ParseError, match=re.escape(message)):
            Choices.parse(line)

    def test_null(self) -> None:
        assert Choices.parse(CHOICES_LINE).maybe is None
        assert Choices.parse(CHOICES_LINE[:-1] + "R").maybe is Color.RED

    @pytest.mark.parametrize(
        ("change", "message"),
        [
            ({"color": "G"}, "expected Color, got str 'G'"),  # though Color.GREEN == "G"
            ({"level": 1}, "expected Level, got int 1"),
            ({"code": "C"}, "expected Literal['A', 'BB'], got str 'C'"),
            ({"num": 7.0}, "expected Literal[7, 42], got float 7.0"),
            ({"num": True}, "expected Literal[7, 42], got bool True"),
        ],
    )
    def test_rejects_other_values(self, change: dict[str, Any], message: str) -> None:
        with pytest.raises(FormatError, match=re.escape(message)):
            Choices.format(replace(CHOICES, **change))


# -- datetime and time -------------------------------------------------------------------


class Stamps(Record, layout=Delimited()):
    iso: datetime
    fmt: Annotated[datetime, Field(fmt="%Y%m%d%H%M%S")]
    at: time
    hhmm: Annotated[time, Field(fmt="%H%M")]
    maybe: datetime | None = None


UTC_PLUS_5 = timezone(timedelta(hours=5, minutes=30))


class TestDatetimeAndTime:
    def test_read_and_write(self) -> None:
        rec = Stamps(
            datetime(2026, 12, 6, 9, 30), datetime(2026, 1, 2, 3, 4, 5), time(23, 59, 1), time(7, 5)
        )
        line = "2026-12-06T09:30:00,20260102030405,23:59:01,0705,"
        assert Stamps.format(rec) == line
        assert Stamps.parse(line) == rec

    @pytest.mark.parametrize(
        ("value", "text"),
        [
            (datetime(2026, 12, 6, 9, 30, 0, 123456), "2026-12-06T09:30:00.123456"),
            (datetime(2026, 12, 6, 9, 30, tzinfo=UTC_PLUS_5), "2026-12-06T09:30:00+05:30"),
            (datetime(2026, 12, 6, tzinfo=UTC), "2026-12-06T00:00:00+00:00"),
        ],
    )
    def test_iso_datetime_forms(self, value: datetime, text: str) -> None:
        line = f"{text},20260102030405,23:59:01,0705,"
        assert Stamps.format(replace(Stamps.parse(line), iso=value)) == line
        assert Stamps.parse(line).iso == value

    @pytest.mark.parametrize(
        ("value", "text"),
        [
            (time(9, 30, 0, 5), "09:30:00.000005"),
            (time(9, 30, tzinfo=UTC_PLUS_5), "09:30:00+05:30"),
        ],
    )
    def test_iso_time_forms(self, value: time, text: str) -> None:
        line = f"2026-12-06T09:30:00,20260102030405,{text},0705,"
        assert Stamps.parse(line).at == value
        assert Stamps.format(Stamps.parse(line)) == line

    def test_fmt_with_an_offset_keeps_it(self) -> None:
        class Zoned(Record, layout=Delimited()):
            at: Annotated[time, Field(fmt="%H:%M%z")]
            when: Annotated[datetime, Field(fmt="%Y-%m-%d %H:%M%z")]

        rec = Zoned.parse("09:30+0530,2026-12-06 09:30+0530")
        assert rec.at == time(9, 30, tzinfo=UTC_PLUS_5)
        assert rec.when == datetime(2026, 12, 6, 9, 30, tzinfo=UTC_PLUS_5)
        assert Zoned.format(rec) == "09:30+0530,2026-12-06 09:30+0530"

    @pytest.mark.parametrize(
        ("column", "text", "message"),
        [
            # Lenient forms Python's parsers accept, rejected by the strict check (§6).
            (
                1,
                "2026-12-06 09:30:00",
                "as datetime: expected an ISO datetime (YYYY-MM-DDTHH:MM:SS)",
            ),
            (1, "2026-12-06T09:30", "as datetime: expected an ISO datetime"),
            (1, "20261206T093000", "as datetime: expected an ISO datetime"),
            (1, "2026-12-06", "as datetime: expected an ISO datetime"),
            (1, "2026-12-06T09:30:00Z", "as datetime: expected an ISO datetime"),
            (2, "2026010203045", "as datetime: expected format '%Y%m%d%H%M%S'"),
            (3, "09:30", "as time: expected an ISO time (HH:MM:SS)"),
            (3, "0930", "as time: expected an ISO time"),
            (3, "25:00:00", "as time: expected an ISO time"),
            (4, "730", "as time: expected format '%H%M'"),
        ],
    )
    def test_invalid(self, column: int, text: str, message: str) -> None:
        cells = ["2026-12-06T09:30:00", "20260102030405", "23:59:01", "0705", ""]
        cells[column - 1] = text
        with pytest.raises(
            ParseError, match=re.escape(f"(column {column}): could not parse {text!r} {message}")
        ):
            Stamps.parse(",".join(cells))

    def test_null(self) -> None:
        line = "2026-12-06T09:30:00,20260102030405,23:59:01,0705,2026-12-07T00:00:00"
        assert Stamps.parse(line).maybe == datetime(2026, 12, 7)

    @pytest.mark.parametrize(
        ("field", "value", "message"),
        [
            ("iso", date(2026, 12, 6), "expected datetime, got date"),
            ("at", datetime(2026, 12, 6), "expected time, got datetime"),
        ],
    )
    def test_rejects_other_types(self, field: str, value: Any, message: str) -> None:
        rec = Stamps(datetime(2026, 12, 6), datetime(2026, 12, 6), time(), time())
        with pytest.raises(FormatError, match=message):
            Stamps.format(replace(rec, **{field: value}))


# -- custom converters -------------------------------------------------------------------


class YesNo:
    """A converter for an annotation punchcard doesn't know."""

    def parse(self, text: str) -> list[str]:
        if not text.startswith("["):
            raise ValueError("expected a [list]")
        return text[1:-1].split(";") if text != "[]" else []

    def format(self, value: list[str]) -> str:
        if any(";" in v for v in value):
            raise ValueError("items can't contain ';'")
        return "[" + ";".join(value) + "]"


class Upper:
    def parse(self, text: str) -> str:
        return text.lower()

    def format(self, value: str) -> str:
        return value.upper()


class Custom(Record, layout=Fixed()):
    items: Annotated[list[str], Field(1, 10, converter=YesNo())]
    name: Annotated[str, Field(11, 16, converter=Upper())]
    maybe: Annotated[list[str] | None, Field(17, 20, converter=YesNo())] = None
    fallback: Annotated[list[str], Field(21, 24, converter=YesNo())] = field(default_factory=list)


class TestCustomConverter:
    def test_read(self) -> None:
        rec = Custom.parse("[a;b]     ANN   [x] [y] ")
        assert rec == Custom(["a", "b"], "ann", ["x"], ["y"])

    def test_write(self) -> None:
        assert Custom.format(Custom(["a"], "ann")) == "[a]       ANN     " + "  []  "

    def test_gets_text_after_strip_and_null_handling(self) -> None:
        rec = Custom.parse("[]                      ")
        assert rec.maybe is None  # Optional and blank: the converter isn't called
        assert rec.fallback == []  # required non-str and blank: the default applies

    def test_blank_required_str_is_passed_to_the_converter(self) -> None:
        assert Custom.parse("[]" + " " * 22).name == ""

    def test_blank_required_non_str_without_default(self) -> None:
        with pytest.raises(ParseError, match=r"field 'items'.*no value in"):
            Custom.parse(" " * 24)

    def test_value_error_on_read_becomes_a_parse_error(self) -> None:
        with pytest.raises(
            ParseError,
            match=re.escape(
                "field 'items' (cols 1-10): could not parse 'nope      ' as list: expected a [list]"
            ),
        ):
            Custom.parse("nope".ljust(24))

    def test_value_error_on_write_becomes_a_format_error(self) -> None:
        with pytest.raises(
            FormatError, match=re.escape("field 'items' (cols 1-10): items can't contain ';'")
        ):
            Custom.format(Custom(["a;b"], "x"))

    def test_result_must_be_str(self) -> None:
        class Bad:
            def parse(self, text: str) -> int:
                return int(text)

            def format(self, value: int) -> Any:
                return value

        class Number(Record, layout=Delimited()):
            n: Annotated[int, Field(converter=Bad())]

        with pytest.raises(FormatError, match="the converter returned int, expected str"):
            Number.format(Number(1))

    def test_other_exceptions_propagate(self) -> None:
        class Broken:
            def parse(self, text: str) -> str:
                raise KeyError(text)

            def format(self, value: str) -> str:
                raise KeyError(value)

        class Rec(Record, layout=Delimited()):
            x: Annotated[str, Field(converter=Broken())]

        with pytest.raises(KeyError):
            Rec.parse("a")
        with pytest.raises(KeyError):
            Rec.format(Rec("a"))

    def test_overrides_a_builtin_type(self) -> None:
        class Comma:
            def parse(self, text: str) -> Decimal:
                return Decimal(text.replace(",", "."))

            def format(self, value: Decimal) -> str:
                return str(value).replace(".", ",")

        class Euro(Record, layout=Delimited(sep=";")):
            amount: Annotated[Decimal, Field(converter=Comma())]

        assert Euro.parse("12,50").amount == Decimal("12.50")
        assert Euro.format(Euro(Decimal("-1.5"))) == "-1,5"

    def test_converter_fields_are_left_aligned_even_for_numbers(self) -> None:
        class Hex:
            def parse(self, text: str) -> int:
                return int(text, 16)

            def format(self, value: int) -> str:
                return f"{value:x}"

        class Counted(Record, layout=Fixed()):
            n: Annotated[int, Field(1, 4, converter=Hex())]

        assert Counted.format(Counted(255)) == "ff  "
        assert Counted.parse("ff  ").n == 255
