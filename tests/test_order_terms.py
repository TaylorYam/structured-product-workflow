"""讀起單建檔（#97）：用 openpyxl 寫出虛構的起單建檔再讀。資料全部虛構。"""

from __future__ import annotations

import datetime as dt
import re
from decimal import Decimal
from pathlib import Path

import pytest

from order_synth import CONFIG, HEADERS, PREFIXES, VALUES, A, B, sheet_line, write_sheet
from sp_workflow.order_terms import (
    NOT_FOUND,
    PENDING,
    READ,
    TDCC_FIELD,
    OrderTermsError,
    collect_orders,
    format_field,
    parse_field,
)
from sp_workflow.product_record import FIELDS


def read(path: Path, text: str):
    return collect_orders(text, path, PREFIXES, CONFIG.calendar)


def test_reads_the_pasted_tdccs_in_order_with_typed_values(tmp_path: Path) -> None:
    other = sheet_line(B, {"Barrier Type": "NONE", "KI Barrier (%)": None, "Coupon p.a. (%)": Decimal("10.17")})
    path = write_sheet(tmp_path / "起單建檔_20261015.xlsx", [sheet_line(A), other, sheet_line("147199990003")])

    rows = read(path, f"{B}\n{A}")

    assert [(r.tdcc, r.status, r.issuer, r.lines) for r in rows] == [(B, READ, "SG", (4,)), (A, READ, "BARC", (3,))]
    assert rows[1].values == VALUES
    assert set(rows[1].values) == set(FIELDS)
    assert rows[0].values["Coupon p.a. (%)"] == Decimal("10.17")  # float 照 Excel 顯示的位數
    assert rows[0].values["KI Barrier (%)"] is None
    assert rows[1].source == path and rows[1].notes == {} and rows[1].conflicts == frozenset()


def test_the_order_sheet_has_no_coupon_barrier(tmp_path: Path) -> None:
    """起單建檔沒有配息門檻（#367）：讀到的列一律空白，DACN 的預設值在 `product_terms.draft_from` 帶。"""
    path = write_sheet(tmp_path / "s.xlsx", [sheet_line(A, {"Product": "DACN"}), sheet_line(B)])

    rows = read(path, f"{A}\n{B}")

    assert [r.values["Coupon Barrier (%)"] for r in rows] == [None, None]
    assert "Coupon Barrier (%)" not in rows[0].notes


def test_a_dacn_with_periodic_ki_is_flagged(tmp_path: Path) -> None:
    """MKI（每期觀察 KI）的 DACN 不支援、維持人工（2026-11-02 使用者決定，#386）：Barrier Type 讀不進來、標紅待確認，要人工處理。"""
    path = write_sheet(tmp_path / "s.xlsx", [sheet_line(A, {"Product": "DACN", "Barrier Type": "MKI"})])

    (row,) = read(path, A)

    assert row.status == PENDING
    assert row.values["Barrier Type"] is None
    assert row.notes == {"Barrier Type": "讀到「MKI」，要選 NONE／EKI／AKI"}


def test_the_old_upfront_header_and_any_column_order_are_accepted(tmp_path: Path) -> None:
    headers = ["Upfront / NotePrice (%)" if h.strip() == "UF (%)" else h for h in reversed(HEADERS)]
    line = sheet_line(A)
    line["Upfront / NotePrice (%)"] = line.pop("UF (%)")
    path = write_sheet(tmp_path / "old.xlsx", [line], headers=headers)

    (row,) = read(path, A)

    assert row.status == READ and row.values["Upfront / NotePrice (%)"] == Decimal("98.5")


JAPAN = {"BBG Code 1": "1111 JT", "BBG Code 2": "2222 JT", "Currency": "JPY"}


@pytest.mark.parametrize(
    ("trade", "strike"),
    [
        (dt.date(2026, 10, 13), dt.date(2026, 10, 14)),  # 週二 → 週三
        (dt.date(2026, 10, 16), dt.date(2026, 10, 19)),  # 週五 → 週一
        (dt.date(2026, 11, 2), dt.date(2026, 11, 4)),  # 11/3 文化の日休市
    ],
)
def test_next_day_open_becomes_open_with_the_next_business_day(tmp_path: Path, trade, strike) -> None:
    line = sheet_line(A, {**JAPAN, "Trade date": trade, "期初價格": "明日開盤價"})
    path = write_sheet(tmp_path / "s.xlsx", [line])

    (row,) = read(path, A)

    assert (row.status, row.notes) == (READ, {})
    assert (row.values["期初價格"], row.values["Trade date"], row.values["Strike date"]) == ("開盤價", trade, strike)


def test_strike_date_equals_trade_date_otherwise(tmp_path: Path) -> None:
    path = write_sheet(tmp_path / "s.xlsx", [sheet_line(A, {**JAPAN, "期初價格": "開盤價"})])

    (row,) = read(path, A)

    assert row.values["Strike date"] == row.values["Trade date"] == dt.date(2026, 10, 15)


def test_next_day_open_without_a_known_market_leaves_the_strike_date_blank(tmp_path: Path) -> None:
    lines = [
        sheet_line(A, {"BBG Code 1": "BMW GY", "BBG Code 2": None, "期初價格": "明日開盤價"}),
        sheet_line(B, {**JAPAN, "Trade date": None, "期初價格": "明日開盤價"}),
    ]
    path = write_sheet(tmp_path / "s.xlsx", lines)

    gy, blank = read(path, f"{A} {B}")

    assert gy.values["Strike date"] is None and gy.status == PENDING and gy.unresolved == {"Strike date"}
    assert gy.notes["Strike date"] == "期初價格是明日開盤價，標的 BMW GY 的交易所不在交易所假日表；請填下一個營業日"
    assert blank.notes["Strike date"] == "期初價格是明日開盤價，Trade date 空白，算不出來"


def test_next_day_open_with_differing_underlyings_leaves_the_strike_date_blank(tmp_path: Path) -> None:
    lines = [
        sheet_line(A, {**JAPAN, "期初價格": "明日開盤價"}),
        sheet_line(A, {**JAPAN, "BBG Code 2": "BBB UN", "期初價格": "明日開盤價"}),
    ]
    path = write_sheet(tmp_path / "s.xlsx", lines)

    (row,) = read(path, A)

    assert row.values["Strike date"] is None and row.unresolved == {"Strike date"}
    assert row.notes["Strike date"] == "期初價格是明日開盤價，BBG Code 好幾列不同，算不出來；請填下一個營業日"


def test_next_day_open_and_open_on_duplicate_lines_differ(tmp_path: Path) -> None:
    lines = [sheet_line(A, {**JAPAN, "期初價格": "明日開盤價"}), sheet_line(A, {**JAPAN, "期初價格": "開盤價"})]
    path = write_sheet(tmp_path / "s.xlsx", lines)

    (row,) = read(path, A)

    assert row.conflicts == {"期初價格", "Strike date"}
    assert row.values["Strike date"] is None
    assert row.notes["Strike date"] == "Trade date 或期初價格好幾列不同，算不出來；請填正確的值"


def test_choices_ignore_case_and_unknown_values_are_left_blank(tmp_path: Path) -> None:
    lines = [
        sheet_line(A, {"KO Type": "DAILY MEMORY", "Barrier Type": "None", "KI Barrier (%)": None}),
        sheet_line(B, {"KO Type": 120, "Barrier Type": "MKI", "Tenor (m)": "15Y", "Trade date": "10/15"}),
    ]
    path = write_sheet(tmp_path / "s.xlsx", lines)

    first, second = read(path, f"{A} {B}")

    assert first.status == READ
    assert (first.values["KO Type"], first.values["Barrier Type"]) == ("Daily Memory", "NONE")
    assert second.status == PENDING
    assert {name: second.values[name] for name in second.notes} == dict.fromkeys(second.notes)
    assert second.notes == {
        "KO Type": "讀到「120」，要選 Daily／Daily Memory／Period End／Period End Memory",
        "Tenor (m)": "讀到「15Y」，不是整數",
        "Barrier Type": "讀到「MKI」，要選 NONE／EKI／AKI",
        "Trade date": "讀到「10/15」，日期要寫成 2026-10-21",
    }


def test_missing_and_malformed_tdccs(tmp_path: Path) -> None:
    path = write_sheet(tmp_path / "起單建檔_20261015.xlsx", [sheet_line(A)])

    missing, short, unknown = read(path, "037199990009, 12345, 999199990001")

    assert (missing.status, missing.issuer, missing.found) == (NOT_FOUND, "SG", False)
    assert missing.notes == {TDCC_FIELD: "起單建檔_20261015.xlsx 裡沒有這檔"}
    assert (short.status, short.notes) == (PENDING, {TDCC_FIELD: "TDCC 要剛好 12 碼數字"})
    assert unknown.status == NOT_FOUND


def test_an_unknown_issuer_prefix_is_noted(tmp_path: Path) -> None:
    path = write_sheet(tmp_path / "s.xlsx", [sheet_line("999199990001")])

    (row,) = read(path, "999199990001")

    assert (row.status, row.issuer) == (PENDING, "")
    assert row.notes == {TDCC_FIELD: "TDCC 前三碼 999 不在上手編號對照"}


def test_identical_duplicate_lines_are_used(tmp_path: Path) -> None:
    path = write_sheet(tmp_path / "s.xlsx", [sheet_line(A), sheet_line(B), sheet_line(A)])

    (row,) = read(path, A)

    assert (row.status, row.lines, row.values, row.notes) == (READ, (3, 5), VALUES, {})


def test_duplicate_lines_are_compared_by_their_read_values(tmp_path: Path) -> None:
    """寫法不同但解讀後一樣（大小寫、數字與文字）不算不同。"""
    same = sheet_line(A, {"KO Type": "DAILY MEMORY", "Barrier Type": "eki", "Tenor (m)": "6"})
    path = write_sheet(tmp_path / "s.xlsx", [sheet_line(A), same])

    (row,) = read(path, A)

    assert (row.status, row.conflicts, row.values) == (READ, frozenset(), VALUES)


def test_different_duplicate_lines_leave_those_fields_for_the_operator(tmp_path: Path) -> None:
    changed = sheet_line(A, {"Coupon p.a. (%)": Decimal(13), "BBG Code 3": "CCC UQ"})
    path = write_sheet(tmp_path / "s.xlsx", [sheet_line(A), changed])

    (row,) = read(path, A)

    assert row.status == PENDING and row.conflicts == {"Coupon p.a. (%)", "BBG Code 3"}
    assert row.values["Coupon p.a. (%)"] is None and row.values["Strike (%)"] == Decimal(80)
    assert row.notes == {
        "BBG Code 3": "這檔有 2 列，這欄不同：第 3 列「空白」、第 4 列「CCC UQ」；請填正確的值",
        "Coupon p.a. (%)": "這檔有 2 列，這欄不同：第 3 列「12.5」、第 4 列「13」；請填正確的值",
    }


def test_ben_rows_get_the_fixed_maturity_only_terms(tmp_path: Path) -> None:
    """BEN 只在到期判定（#373、ADR 0029）：不管起單建檔填什麼，Non-Call = 天期、Period End、NONE、沒有 KI；
    好幾列在這幾欄不同也不用作業人員填。參與率起單建檔沒有，讀取結果是空白（預設值在 draft_from 帶）。"""
    ben = {"Product": "BEN", "Guaranteed Periods (m)": 1, "KO Type": "Daily Memory", "KI Barrier (%)": Decimal(65)}
    other = sheet_line(A, {**ben, "KO Type": "Period End", "Guaranteed Periods (m)": 3})
    path = write_sheet(tmp_path / "s.xlsx", [sheet_line(A, ben), other])

    (row,) = read(path, A)

    assert (row.status, row.conflicts, row.notes) == (READ, frozenset(), {})
    fixed = ("Guaranteed Periods (m)", "KO Type", "Barrier Type", "KI Barrier (%)", "Participation (%)")
    assert [row.values[name] for name in fixed] == [6, "Period End", "NONE", None, None]


@pytest.mark.parametrize(
    ("product", "participation"),
    [
        ("Regular BEN", Decimal(100)),
        ("Digital BEN", Decimal(0)),
        ("  digital  ben ", Decimal(0)),
        ("REGULAR ben", Decimal(100)),
    ],
)
def test_a_payoff_in_front_of_ben_sets_its_participation(tmp_path: Path, product, participation) -> None:
    """起單建檔的 Product 寫成 `Regular BEN`／`Digital BEN`（#678）：Product 存 BEN、參與率照型態（Regular 100、
    Digital 0），不分大小寫、不看多的空白；BEN 的固定值照常套用。"""
    path = write_sheet(tmp_path / "s.xlsx", [sheet_line(A, {"Product": product, "KO Type": "Daily Memory"})])

    (row,) = read(path, A)

    assert (row.status, row.notes) == (READ, {})
    assert (row.values["Product"], row.values["Participation (%)"]) == ("BEN", participation)
    assert (row.values["Guaranteed Periods (m)"], row.values["KO Type"]) == (6, "Period End")


@pytest.mark.parametrize("product", ["BEN", "Digital Note", "Digital", "Regular FCN", "Digital BEN Note"])
def test_other_products_keep_their_text_and_no_participation(tmp_path: Path, product) -> None:
    """只寫 BEN 的參與率照舊留空白（預設值在 draft_from 帶）；`Digital Note` 是另一種商品，其他寫法也不認（#678）。"""
    (row,) = read(write_sheet(tmp_path / "s.xlsx", [sheet_line(A, {"Product": product})]), A)

    assert (row.values["Product"], row.values["Participation (%)"]) == (product, None)


@pytest.mark.parametrize(("ko", "barrier"), [(Decimal(90), Decimal(90)), (None, None)])
def test_a_ben_ko_column_is_its_bonus_barrier(tmp_path: Path, ko, barrier) -> None:
    """起單建檔 BEN 的 KO Barrier (%) 是紅利門檻（#406、ADR 0029）：放進配息門檻、KO% 空白（預設沒有 KO）；
    KO 欄空白時配息門檻也空白（預設值在 draft_from 帶執行價）。FCN 的 KO 欄照舊。"""
    path = write_sheet(tmp_path / "s.xlsx", [sheet_line(A, {"Product": "BEN", "KO Barrier (%)": ko})])

    (row,) = read(path, A)

    assert (row.values["KO Barrier (%)"], row.values["Coupon Barrier (%)"]) == (None, barrier)
    (fcn,) = read(write_sheet(tmp_path / "f.xlsx", [sheet_line(A)]), A)
    assert (fcn.values["KO Barrier (%)"], fcn.values["Coupon Barrier (%)"]) == (Decimal(100), None)


def test_different_ben_ko_lines_leave_the_bonus_barrier_for_the_operator(tmp_path: Path) -> None:
    """好幾列的 KO 欄不同：問題跟著搬到配息門檻（#406）。"""
    ben = {"Product": "BEN", "KO Barrier (%)": Decimal(90)}
    path = write_sheet(
        tmp_path / "s.xlsx", [sheet_line(A, ben), sheet_line(A, {**ben, "KO Barrier (%)": Decimal(100)})]
    )

    (row,) = read(path, A)

    assert row.conflicts == {"Coupon Barrier (%)"}
    assert row.notes == {"Coupon Barrier (%)": "這檔有 2 列，這欄不同：第 3 列「90」、第 4 列「100」；請填正確的值"}
    assert (row.values["KO Barrier (%)"], row.values["Coupon Barrier (%)"]) == (None, None)


@pytest.mark.parametrize(
    ("make", "message"),
    [
        (lambda p: write_sheet(p, [sheet_line()], sheets=2), "有 2 張工作表；請選每天的起單建檔"),
        (lambda p: write_sheet(p, [sheet_line()], headers=[h for h in HEADERS if h != "TDCC"]), "找不到表頭"),
        (
            lambda p: write_sheet(p, [sheet_line()], headers=[h for h in HEADERS if h not in ("期初價格", "KO Type")]),
            "表頭少了：KO Type、期初價格",
        ),
        (lambda p: write_sheet(p, [sheet_line()], headers=[*HEADERS, "Tenor (M)"]), "表頭有兩欄都是「Tenor (m)」"),
        (lambda p: p.write_bytes(b"not excel") and p, "起單建檔打不開"),
        (lambda p: p, "起單建檔不存在"),
    ],
)
def test_files_that_are_not_a_daily_sheet_stop_the_batch(tmp_path: Path, make, message) -> None:
    path = make(tmp_path / "s.xlsx")

    with pytest.raises(OrderTermsError, match=re.escape(message)):
        read(path, A)


def test_no_pasted_tdcc_stops_the_batch(tmp_path: Path) -> None:
    with pytest.raises(OrderTermsError, match="沒有輸入 TDCC"):
        read(tmp_path / "s.xlsx", " \n")


def test_parse_and_format_fields() -> None:
    assert parse_field("Strike (%)", " 80% ") == Decimal(80)
    assert parse_field("Strike (%)", 80.83) == Decimal("80.83")
    assert parse_field("Tenor (m)", "12") == 12
    assert parse_field("Tenor (m)", 6.0) == 6
    assert parse_field("KO Type", "daily memory") == "Daily Memory"
    assert parse_field("BBG Code 1", 2330) == "2330"
    assert parse_field("Issue date", "") is None
    assert parse_field("Issue date", "-") is None
    assert parse_field("Maturity date", "22-Apr-27") == dt.date(2027, 4, 22)
    assert parse_field("Maturity date", dt.datetime(2027, 4, 22)) == dt.date(2027, 4, 22)
    for name, raw, message in (
        ("Strike (%)", "八十", "不是數字"),
        ("Tenor (m)", "6.5", "不是整數"),
        ("Tenor (m)", True, "要填整數"),
        ("Trade date", "10/15", "日期要寫成 2026-10-21"),
        ("Trade date", dt.datetime(2026, 10, 15, 9, 30), "日期不能有時間"),
        ("Barrier Type", "MKI", "要選 NONE／EKI／AKI"),
    ):
        with pytest.raises(ValueError, match=message):
            parse_field(name, raw)
    assert format_field(Decimal("80.000000")) == "80"
    assert format_field(Decimal("2.150000")) == "2.15"
    assert format_field(dt.date(2026, 10, 15)) == "2026-10-15"
    assert format_field(None) == ""
