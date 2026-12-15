"""核對條件與風險等級的價格來源（#722）：資料庫的股價表（`StoredEntryPrices`、`StoredVolatilities`）與備援的價格檔
資料夾（`FileEntryPrices`、`FileVolatilities`）各自決定用哪一份、各自寫原因；`calculate`、`assess` 只補 `UL_n 代碼：`。

備援拿掉「Strike date + 1」的假造取價日後（使用者 2026-12-15 同意的兩項行為變更）：
- 價格檔的價格不是正數：原因寫出那一份價格檔與欄名。
- Strike date 剛好是假日表涵蓋範圍的最後一天：照常算出（以前擋下）。
資料全部虛構（tests/price_synth.py）。
"""

from __future__ import annotations

import dataclasses
import datetime as dt
from decimal import Decimal
from pathlib import Path

import pytest

import price_synth
from fcn_checker.trading_calendar import Market, TradingCalendar
from sp_workflow.backup_source import FILE_AFTER, FileEntryPrices, FileVolatilities
from sp_workflow.check_terms import (
    CLOSE,
    DONE,
    OPEN,
    TO_CONFIRM,
    Entry,
    ProductTerms,
    Quote,
    StoredEntryPrices,
    TradeRow,
    calculate,
)
from sp_workflow.price_files import PriceFolder
from sp_workflow.risk_level import RiskTerms, StoredVolatilities, Volatilities, Volatility

THU, FRI, MON = dt.date(2026, 10, 15), dt.date(2026, 10, 16), dt.date(2026, 10, 19)
HOLIDAY = dt.date(2026, 10, 14)  # 虛構的美國休市日（週三）


def calendar(through: dt.date = dt.date(2026, 12, 31)) -> TradingCalendar:
    """虛構的假日表：只有美國，涵蓋到 `through`。"""
    us = Market("US", "美國", frozenset({"UN", "UW"}), dt.date(2026, 1, 1), through, frozenset({HOLIDAY}))
    return TradingCalendar(1, (us,))


CALENDAR = calendar()


def product(**changes: object) -> ProductTerms:
    terms = ProductTerms(
        tdcc="029199990001",
        currency="USD",
        trade_date=THU,
        strike_date=THU,
        initial_pricing=CLOSE,
        underlyings=("AAA UW", "BBB UN", None, None, None),
        strike_pct=Decimal(80),
        ko_pct=Decimal(100),
        barrier_type="NONE",
        ki_pct=None,
        upfront_pct=Decimal("1.99"),
    )
    return dataclasses.replace(terms, **changes)


def trades(day: dt.date = THU) -> list[TradeRow]:
    return [TradeRow(day, "USD", Decimal(100000), "台北", Decimal("0.0199"))]


def risk_terms(**changes: object) -> RiskTerms:
    base = RiskTerms("029199990001", "BARC", THU, 6, ("AAA UW", "BBB UN", None, None, None))
    return dataclasses.replace(base, **changes)


# ---------- 資料庫：進場價（StoredEntryPrices） ----------


def test_the_database_waits_for_a_price_file_after_the_strike_date() -> None:
    entry = StoredEntryPrices([THU], {}, CALENDAR).entry(product(), CLOSE)

    assert entry == Entry(None, waiting="還沒有取價日比 Strike date 2026-10-15 晚的股價檔")


@pytest.mark.parametrize(
    ("quote", "pricing", "value"),
    [
        (Quote(Decimal("100.5"), Decimal("99.25")), CLOSE, Decimal("100.5")),
        (Quote(Decimal("100.5"), Decimal("99.25")), OPEN, Decimal("99.25")),
        (None, CLOSE, "股價檔（取價日 2026-10-16）沒有這個代碼"),
        (Quote(None, None, conflict=True), CLOSE, "股價檔（取價日 2026-10-16）這個代碼有好幾列、值不同"),
        (Quote(None, Decimal(1)), CLOSE, "股價檔（取價日 2026-10-16）沒有最新收盤價"),
        (Quote(Decimal(1), None), OPEN, "股價檔（取價日 2026-10-16）沒有最新開盤價"),
    ],
    ids=["收盤價", "開盤價", "沒有代碼", "衝突", "沒有收盤價", "沒有開盤價"],
)
def test_the_database_answers_each_code_with_a_value_or_reason(quote, pricing, value) -> None:
    quotes = {(FRI, "BBB UN"): Quote(Decimal(50), Decimal(49))}
    if quote is not None:
        quotes[(FRI, "AAA UW")] = quote

    entry = StoredEntryPrices([THU, FRI, MON], quotes, CALENDAR).entry(product(), pricing)

    assert (entry.price_date, entry.where) == (FRI, "股價檔（取價日 2026-10-16）")
    assert entry.column == ("最新收盤價" if pricing == CLOSE else "最新開盤價")
    assert entry.values["AAA UW"] == value


def test_the_database_checks_the_calendar_between_the_strike_date_and_the_price_file() -> None:
    quotes = {(MON, "AAA UW"): Quote(Decimal(1), Decimal(1)), (MON, "BMW GY"): Quote(Decimal(1), Decimal(1))}
    terms = product(underlyings=("AAA UW", "BMW GY", None, None, None))

    values = StoredEntryPrices([MON], quotes, CALENDAR).entry(terms, CLOSE).values

    assert values["AAA UW"] == (
        "Strike date 2026-10-15 和取價日 2026-10-19 之間還有美國的交易日 2026-10-16（是不是漏匯了股價檔？）"
    )
    assert values["BMW GY"] == "交易所不在交易所假日表，無法確認股價檔是不是 Strike date 的價格"


def test_a_database_price_that_is_not_positive_names_the_price_file() -> None:
    quotes = {(FRI, "AAA UW"): Quote(Decimal(0), Decimal(1)), (FRI, "BBB UN"): Quote(Decimal(50), Decimal(49))}

    result = calculate(product(), trades(), StoredEntryPrices([FRI], quotes, CALENDAR), set())

    assert (result.status, result.reason) == (
        TO_CONFIRM,
        "UL_1 AAA UW：股價檔（取價日 2026-10-16）的最新收盤價 0 不是正數",
    )


def test_the_database_keeps_the_strike_date_to_price_file_span_inside_the_calendar() -> None:
    """正式流程照舊：Strike date 是涵蓋範圍最後一天時，取價日在範圍外，擋下。"""
    quotes = {(FRI, "AAA UW"): Quote(Decimal(1), Decimal(1))}
    terms = product(underlyings=("AAA UW", None, None, None, None))

    values = StoredEntryPrices([FRI], quotes, calendar(through=THU)).entry(terms, CLOSE).values

    assert values["AAA UW"] == "2026-10-15～2026-10-16 不在美國假日表的涵蓋範圍（2026-01-01～2026-10-15）"


# ---------- 資料庫：波動率（StoredVolatilities） ----------


def test_the_database_has_no_volatility_file_before_the_trade_date() -> None:
    answer = StoredVolatilities([FRI], {}).volatilities(risk_terms())

    assert answer == Volatilities(None, missing="沒有取價日在交易日 2026-10-15 以前（含）的股價檔")


def test_the_database_answers_each_volatility_with_a_value_or_reason() -> None:
    found = {(THU, "AAA UW"): Volatility(Decimal("31.5")), (THU, "BBB UN"): Volatility(None)}
    codes = ("AAA UW", "BBB UN", "CCC UN", "DDD UN", None)
    found[(THU, "CCC UN")] = Volatility(None, conflict=True)

    answer = StoredVolatilities([THU], found).volatilities(risk_terms(underlyings=codes))

    assert answer.price_date == THU
    assert answer.values == {
        "AAA UW": Decimal("31.5"),
        "BBB UN": "股價檔（取價日 2026-10-15）沒有 200 日波動率",
        "CCC UN": "股價檔（取價日 2026-10-15）這個代碼有好幾列、值不同",
        "DDD UN": "股價檔（取價日 2026-10-15）沒有這個代碼，交易日之後也還沒有一份所有標的都有的股價檔",
    }


# ---------- 備援：進場價（FileEntryPrices） ----------


def folder_of(tmp_path: Path, files: dict[dt.date, list[tuple]]) -> PriceFolder:
    return PriceFolder(price_synth.write_folder(tmp_path / "價格檔", files))


def test_the_price_file_answers_with_its_name_and_column(tmp_path: Path) -> None:
    folder = folder_of(
        tmp_path, {FRI: [price_synth.line("AAA UW", 12.5, last=THU), price_synth.line("BBB UN", last=THU)]}
    )

    entry = FileEntryPrices(folder, CALENDAR, next_open=False).entry(product(), CLOSE)

    assert (entry.price_date, entry.where, entry.column) == (FRI, "價格檔 20261016.xlsx ", "昨日收盤價")
    assert entry.values == {"AAA UW": Decimal("12.5"), "BBB UN": Decimal("100.5")}


def test_the_next_open_uses_the_strike_date_file(tmp_path: Path) -> None:
    line = price_synth.line("AAA UW", last=THU, today=FRI, today_open=7)
    folder = folder_of(tmp_path, {FRI: [line], MON: [price_synth.line("AAA UW", last=FRI)]})
    terms = product(strike_date=FRI, initial_pricing=OPEN, underlyings=("AAA UW", None, None, None, None))

    entry = FileEntryPrices(folder, CALENDAR, next_open=True).entry(terms, OPEN)

    assert (entry.price_date, entry.column, entry.values) == (FRI, "今日開盤價", {"AAA UW": Decimal(7)})


@pytest.mark.parametrize(
    ("files", "reason"),
    [
        (
            {},
            "期初價格是收盤價（Strike date 2026-10-15）：找不到 20261016.xlsx，也沒有更晚的價格檔（價格檔資料夾：",
        ),
        (
            {FRI: [price_synth.line("AAA UW", last=THU)]},
            "期初價格是收盤價（Strike date 2026-10-15），價格檔 20261016.xlsx：UL_2 BBB UN：沒有這個代碼，算不出進場價",
        ),
    ],
    ids=["沒有檔", "缺代碼"],
)
def test_the_price_file_blocks_before_calculating(tmp_path: Path, files, reason) -> None:
    folder = folder_of(tmp_path, files)

    assert reason in FileEntryPrices(folder, CALENDAR, next_open=False).blocked(product())


def test_the_price_file_entry_answers_even_without_blocking_first(tmp_path: Path) -> None:
    """直接呼叫 `entry`（不先 `blocked`）：找不到檔時等股價，不能用的代碼寫原因。"""
    missing = FileEntryPrices(folder_of(tmp_path / "空", {}), CALENDAR, next_open=False).entry(product(), CLOSE)
    folder = folder_of(tmp_path, {FRI: [price_synth.line("AAA UW", last=THU)]})
    entry = FileEntryPrices(folder, CALENDAR, next_open=False).entry(product(), CLOSE)

    assert missing.price_date is None
    assert missing.waiting.startswith("期初價格是收盤價（Strike date 2026-10-15）：找不到 20261016.xlsx")
    assert entry.values == {"AAA UW": Decimal("100.5"), "BBB UN": "沒有這個代碼"}


def test_vwap_reads_no_price_file(tmp_path: Path) -> None:
    folder = folder_of(tmp_path, {})

    assert FileEntryPrices(folder, CALENDAR, next_open=False).blocked(product(initial_pricing="VWAP")) == ""
    assert folder.used == ()


def test_the_price_file_still_needs_the_strike_date_to_be_a_trading_day(tmp_path: Path) -> None:
    lines = [price_synth.line("AAA UW", last=HOLIDAY), price_synth.line("BMW GY", last=HOLIDAY)]
    folder = folder_of(tmp_path, {THU: lines})
    terms = product(trade_date=HOLIDAY, strike_date=HOLIDAY, underlyings=("AAA UW", "BMW GY", None, None, None))

    values = FileEntryPrices(folder, CALENDAR, next_open=False).entry(terms, CLOSE).values

    assert values["AAA UW"] == "Strike date 2026-10-14 不是美國的交易日"
    assert values["BMW GY"] == "交易所不在交易所假日表，無法確認股價檔是不是 Strike date 的價格"


def test_a_price_file_price_that_is_not_positive_names_the_file_and_column(tmp_path: Path) -> None:
    """行為變更（使用者 2026-12-15 同意）：以前寫「股價檔（取價日 Strike date + 1）的最新收盤價…」。"""
    lines = [price_synth.line("AAA UW", -1.5, last=THU), price_synth.line("BBB UN", last=THU)]
    prices = FileEntryPrices(folder_of(tmp_path, {MON: lines}), CALENDAR, next_open=False)

    result = calculate(product(), trades(), prices, set())

    assert prices.blocked(product()) == ""
    assert (result.status, result.reason) == (
        TO_CONFIRM,
        "UL_1 AAA UW：價格檔 20261019.xlsx 的昨日收盤價 -1.5 不是正數",
    )


def test_a_strike_date_on_the_last_covered_day_is_priced_from_the_price_file(tmp_path: Path) -> None:
    """行為變更（使用者 2026-12-15 同意）：價格檔的列已核對是 Strike date 的價格，假日表只看 Strike date；
    以前把價格檔當成 Strike date + 1 的股價檔，涵蓋範圍的最後一天擋下。"""
    lines = [price_synth.line("AAA UW", 20, last=THU), price_synth.line("BBB UN", 40, last=THU)]
    folder = folder_of(tmp_path, {FRI: lines})

    result = calculate(product(), trades(), FileEntryPrices(folder, calendar(through=THU), next_open=False), set())
    after = FileEntryPrices(folder, calendar(through=dt.date(2026, 10, 14)), next_open=False).entry(product(), CLOSE)

    assert (result.status, result.reason) == (DONE, "")
    assert [p.initial for p in result.prices] == [Decimal("20.0000"), Decimal("40.0000")]
    assert after.values["AAA UW"] == "2026-10-15 不在美國假日表的涵蓋範圍（2026-01-01～2026-10-14）"


# ---------- 備援：波動率（FileVolatilities） ----------


def test_the_volatility_file_after_the_trade_date_is_missing(tmp_path: Path) -> None:
    answer = FileVolatilities(folder_of(tmp_path, {THU: [price_synth.line("AAA UW", last=HOLIDAY)]})).volatilities(
        risk_terms()
    )

    assert answer.price_date is None and answer.values == {}
    assert answer.missing.startswith(f"{FILE_AFTER}，找不到 20261016.xlsx，也沒有更晚的價格檔（價格檔資料夾：")


def test_the_volatility_file_answers_each_code_with_its_name(tmp_path: Path) -> None:
    """原因寫出讀的那一份；`price_date` 照舊是交易日（使用者 2026-12-15：不改）。"""
    lines = [
        price_synth.line("AAA UW", last=THU, vol=31.5),
        price_synth.line("BBB UN", last=THU, vol=None),
        price_synth.line("CCC UN", last=THU, vol=1),
        price_synth.line("CCC UN", last=THU, vol=2),
    ]
    terms = risk_terms(underlyings=("AAA UW", "BBB UN", "CCC UN", "DDD UN", None))

    answer = FileVolatilities(folder_of(tmp_path, {MON: lines})).volatilities(terms)

    assert answer.price_date == THU
    assert answer.values == {
        "AAA UW": Decimal("31.5"),
        "BBB UN": "價格檔 20261019.xlsx 沒有 200 日波動率",
        "CCC UN": "價格檔 20261019.xlsx 這個代碼有好幾列、值不同",
        "DDD UN": "價格檔 20261019.xlsx 沒有這個代碼",
    }
