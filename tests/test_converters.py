"""Read and write tests for every Milestone 1 row of the §6 conversion table."""

import re
from dataclasses import field
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any

import pytest

from punchcard import Field, Fixed, FormatError, ParseError, Record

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

    @pytest.mark.parametrize("text", ["-  1", "  +1", " 1 2", "1_00", "  ١٢", " 0x1", " 1.0"])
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

    @pytest.mark.parametrize("text", ["    1e5", "      1.", "     .5", "   -1.5", "NaN"])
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
