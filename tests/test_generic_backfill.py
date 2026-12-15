"""回填通用（#364）：ELN 通用回補格式以 TDCC 從資料庫回填 ISIN、比價日；期初定價 VWAP 或 Strike date 不是交易日
（明日開盤價，#598）的列另回填各標的價格。

資料庫測試對真的 PostgreSQL；表、商品、價格與日期全部虛構。每格的決定（`decide_row`，#724）不建工作簿、不連資料庫直接測。
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path

import openpyxl
import pytest

from db_synth import check_terms, inventory, seed_products
from fcn_checker.check_config import ConfigPaths
from fcn_checker.config import load_reference_format
from sp_workflow.generic_backfill import (
    NOT_FOUND,
    CellWrite,
    FillValues,
    GenericBackfillError,
    GenericLine,
    backfill_generic,
    decide_row,
    find_columns,
)
from sp_workflow.product_record import UnderlyingPrice
from sp_workflow.window_actions import fill_generic

CONFIG_DIR = Path(__file__).resolve().parents[1] / "config"
FMT = load_reference_format(CONFIG_DIR / "reference_sheet.toml")
PATHS = ConfigPaths.with_fallback(CONFIG_DIR / "review_standard.toml")
HEADERS = [
    "TS/IIS完成檢核", "交易日期", "Product", "TDCC Code", "ISIN Code", "私銀註記", "UF", "計價幣別", "單位面額",
    "交易日", "發行日", *(f"比價日_{n}" for n in range(1, 13)), "下一比價日", "最終比價日", "到期日", "期初定價",
    "KO(%)", "KO(Freq)", "KO(memo)", "K(%)", "KI(%)", "KI(Freq)", "Coupon p.a. (%)", "天期(月)", "Non-Call(月)",
    *(f"UL_{i}{s}" for i in range(1, 6) for s in ("", "_進場價", "_執行價", "_下限價", "_KO價", "_Memo")),
]  # fmt: skip
A, B, C, D = (f"14719999000{i}" for i in range(1, 5))
DAY_1, DAY_6 = dt.date(2026, 11, 23), dt.date(2027, 4, 22)
TRADE = dt.datetime(2026, 10, 15)


def sheet_row(tdcc: str, **cells) -> dict:
    """ELN 通用回補格式的一列：ISIN 與比價日空白，兩檔標的、收盤價（價格已填）。"""
    row = {
        "TS/IIS完成檢核": "待檢核",
        "交易日期": TRADE,
        "Product": "FCN",
        "TDCC Code": tdcc,
        "私銀註記": "#VALUE!",
        "交易日": TRADE,
        "期初定價": "收盤價",
        "UL_1": "AAA UW",
        "UL_1_進場價": 100,
        "UL_1_執行價": 80,
        "UL_1_下限價": 65,
        "UL_1_KO價": 100,
        "UL_2": "BBB UN",
        "UL_2_進場價": 50.5,
        "UL_2_執行價": 40.4,
        "UL_2_下限價": 32.825,
        "UL_2_KO價": 50.5,
        **{f"UL_{i}{s}": "-" for i in range(3, 6) for s in ("", "_進場價", "_執行價", "_下限價", "_KO價")},
    }
    row.update(cells)
    return row


def write_sheet(path: Path, rows: list[dict], headers: list[str] = HEADERS) -> Path:
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = "工作表2"
    sheet.append(headers)
    for row in rows:
        sheet.append([row.get(h) for h in headers])
    for r in range(2, sheet.max_row + 1):
        sheet.cell(row=r, column=2).number_format = "mm-dd-yy"
    book.save(path)
    return path


def filled(pg, tdcc: str, *, isin: str | None = "XS0000000001", vwap: bool = False, prices: bool = True) -> None:
    """資料庫一檔核對寫回過的商品：ISIN、比價日（1、6 有值，其他是不需要填的期別）、兩檔標的的價格。"""
    seed_products(
        pg, [inventory(tdcc, [("台北", 10000)], **{"ISIN Code": isin, "期初定價": "VWAP" if vwap else "收盤價"})]
    )
    for slot in range(1, 13):
        value = {1: DAY_1, 6: DAY_6}.get(slot)
        pg.execute("INSERT INTO workflow.autocall_date (tdcc, slot, value) VALUES (%s, %s, %s)", (tdcc, slot, value))
    check_terms(pg, tdcc)
    for seq, code, initial, ki in ((1, "AAA UW", "101.25", "65.8125"), (2, "BBB UN", "52", None)):
        values = (initial, "81", ki, initial) if prices else (None, None, None, None)
        pg.execute(
            "INSERT INTO workflow.underlying_price (tdcc, seq, code, initial_price, strike_price, ki_price, ko_price)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (tdcc, seq, code, *values),
        )


def read_back(path: Path) -> dict[str, dict]:
    sheet = openpyxl.load_workbook(path).active
    headers = [c.value for c in sheet[1]]
    return {row[3]: dict(zip(headers, row, strict=True)) for row in sheet.iter_rows(min_row=2, values_only=True)}


def lines(receipt) -> dict[str, tuple[int, tuple[str, ...]]]:
    return {line.tdcc: (line.filled, line.reasons) for line in receipt.lines}


# ---------- 每格的決定（`decide_row`：不建工作簿，#724） ----------

NAMES = dict(enumerate(HEADERS, 1))  # 欄號 → 欄名
COLUMNS = find_columns("回補", {name: [column] for column, name in NAMES.items()}, FMT)
ISIN = "XS0000000001"


def at(cells: dict[str, object]) -> dict[int, object]:
    """{欄名: 值} → {欄號: 值}。"""
    return {HEADERS.index(name) + 1: value for name, value in cells.items()}


def writes(*cells: tuple[str, object]) -> tuple[CellWrite, ...]:
    return tuple(CellWrite(HEADERS.index(name) + 1, value) for name, value in cells)


def test_decide_row_fills_blanks_keeps_different_values_and_overwrites_a_dash() -> None:
    found = FillValues(ISIN, {n: {1: DAY_1, 6: DAY_6}.get(n) for n in range(1, 13)}, (), None)
    cells = at(
        {
            "Product": " FCN ",
            "ISIN Code": "XS9999999999",
            "比價日_1": "-",
            "比價日_2": "#VALUE!",
            "比價日_3": "-",
            "比價日_6": dt.datetime.combine(DAY_6, dt.time()),
            "比價日_7": "見說明書",
            "期初定價": "收盤價",
        }
    )

    decided = decide_row(cells, A, COLUMNS, NAMES, found, "資料庫", FMT, errors={HEADERS.index("比價日_2") + 1})

    assert decided.line == GenericLine(
        A,
        "FCN",
        9,
        (
            "ISIN Code 表上是 XS9999999999、資料庫是 XS0000000001，保留原值",
            "比價日_7 表上是 見說明書、資料庫是 -，保留原值",
        ),
        ("比價日_1 表上是 -，改成資料庫的 2026-11-23",),
    )
    assert decided.writes == writes(
        ("比價日_1", DAY_1),
        ("比價日_2", "-"),  # 錯誤值算空白
        ("比價日_4", "-"),
        ("比價日_5", "-"),
        *((f"比價日_{n}", "-") for n in range(8, 13)),
    ), "相同的值（比價日_3 的 -、比價日_6 的日期）不寫"
    kept = decide_row(cells, A, COLUMNS, NAMES, found, "資料庫", FMT)
    assert "比價日_2 表上是 #VALUE!、資料庫是 -，保留原值" in kept.line.reasons, "不是錯誤值時照一般的值保留"


def test_decide_row_overwrites_prices_matched_by_code_for_vwap() -> None:
    prices = (
        UnderlyingPrice(1, " aaa uw", Decimal("101.25"), Decimal("81"), None, Decimal("101.25")),
        UnderlyingPrice(2, "CCC JT", None, None, None, None),
    )
    found = FillValues(ISIN, None, prices, None)
    cells = at(
        {
            "ISIN Code": ISIN,
            "期初定價": "VWAP",
            "UL_1": "AAA UW",
            "UL_1_進場價": 100,
            "UL_1_執行價": 81.0,
            "UL_2": "BBB UN",
            "UL_3": "-",
        }
    )

    decided = decide_row(cells, A, COLUMNS, NAMES, found, "核對結果檔", FMT)

    assert decided.line.reasons == ("核對結果檔還沒有比價日", "UL_2 BBB UN 核對結果檔這檔沒有這個標的")
    assert decided.writes == writes(
        ("UL_1_進場價", Decimal("101.25")),  # 價格欄已有不同值：以來源覆寫
        ("UL_1_下限價", "-"),
        ("UL_1_KO價", Decimal("101.25")),
    ), "ISIN、執行價相同不寫"
    assert decided.line.filled == 3


def test_decide_row_writes_nothing_when_the_source_has_no_values() -> None:
    decided = decide_row(at({"Product": "DACN"}), A, COLUMNS, NAMES, NOT_FOUND, "資料庫", FMT)

    assert decided.line == GenericLine(A, "DACN", 0, (NOT_FOUND,)) and decided.writes == ()


@pytest.mark.db
def test_isin_and_compare_dates_are_filled_and_unknown_products_stay_blank(pg, tmp_path: Path) -> None:
    filled(pg, A)
    source = write_sheet(tmp_path / "通用.xlsx", [sheet_row(A), sheet_row(B, Product="Range Accrual")])
    before = source.read_bytes()

    receipt = backfill_generic(pg, source, tmp_path / "通用_回填.xlsx", FMT)

    assert lines(receipt) == {A: (13, ()), B: (0, (NOT_FOUND,))}
    assert (receipt.cells, receipt.not_found, receipt.with_reasons) == (13, 1, 0)
    assert source.read_bytes() == before, "原檔不動"
    out = read_back(tmp_path / "通用_回填.xlsx")
    assert out[A]["ISIN Code"] == "XS0000000001"
    assert out[A]["比價日_1"] == dt.datetime(2026, 11, 23) and out[A]["比價日_6"] == dt.datetime(2027, 4, 22)
    assert {out[A][f"比價日_{n}"] for n in (2, 3, 4, 5, *range(7, 13))} == {"-"}, "不需要填的期別寫空值寫法"
    assert out[A]["UL_1_進場價"] == 100, "不是 VWAP 的價格欄不動"
    assert out[B]["ISIN Code"] is None and out[B]["比價日_1"] is None, "資料庫沒有這檔：維持空白"
    assert out[A]["私銀註記"] == "#VALUE!" and out[A]["TS/IIS完成檢核"] == "待檢核", "其他格不動"
    sheet = openpyxl.load_workbook(tmp_path / "通用_回填.xlsx").active
    assert sheet["L2"].number_format == "mm-dd-yy", "日期沿用表上既有日期格的顯示格式"


@pytest.mark.db
def test_existing_values_are_kept_unless_vwap_prices(pg, tmp_path: Path) -> None:
    filled(pg, A)
    filled(pg, B, vwap=True)
    source = write_sheet(
        tmp_path / "通用.xlsx",
        [
            sheet_row(A, **{"ISIN Code": "XS9999999999", "比價日_1": dt.datetime(2026, 11, 23)}),
            sheet_row(B, 期初定價="VWAP", UL_1="aaa uw", UL_2_進場價=None, UL_2_執行價=None),
        ],
    )

    receipt = backfill_generic(pg, source, tmp_path / "out.xlsx", FMT)

    count, reasons = lines(receipt)[A]
    assert count == 11 and reasons == ("ISIN Code 表上是 XS9999999999、資料庫是 XS0000000001，保留原值",)
    out = read_back(tmp_path / "out.xlsx")
    assert out[A]["ISIN Code"] == "XS9999999999", "不一致保留原值"
    assert lines(receipt)[B] == (13 + 8, ()), "VWAP：兩檔標的各四格（含覆寫）"
    assert [out[B][f"UL_1_{c}"] for c in ("進場價", "執行價", "下限價", "KO價")] == [101.25, 81, 65.8125, 101.25]
    assert [out[B][f"UL_2_{c}"] for c in ("進場價", "執行價", "下限價", "KO價")] == [52, 81, "-", 52], "資料庫空白寫 -"
    assert out[B]["UL_3_進場價"] == "-", "沒有的標的不動"


@pytest.mark.db
def test_next_day_open_prices_are_filled_when_the_strike_date_is_after_the_trade_date(pg, tmp_path: Path) -> None:
    """資料庫 Strike date 不是 Trade date（明日開盤價，#598）：表上期初定價是開盤價也回填價格，不同值以資料庫覆寫；
    資料庫還沒有價格時維持空白；Strike date 等於 Trade date 的開盤價照舊不動。"""
    for tdcc in (A, B, C):
        filled(pg, tdcc, prices=tdcc != B)
    pg.execute("UPDATE workflow.product SET strike_date = trade_date + 1 WHERE tdcc IN (%s, %s)", (A, B))
    pg.execute("UPDATE workflow.product SET strike_date = trade_date WHERE tdcc = %s", (C,))
    source = write_sheet(
        tmp_path / "通用.xlsx",
        [
            sheet_row(A, 期初定價="開盤價", UL_2_進場價=None, UL_2_執行價=None),
            sheet_row(B, 期初定價="開盤價", UL_1_進場價=None),
            sheet_row(C, 期初定價="開盤價"),
        ],
    )

    receipt = backfill_generic(pg, source, tmp_path / "out.xlsx", FMT)

    assert lines(receipt)[A] == (13 + 8, ()), "兩檔標的各四格（含覆寫）"
    assert lines(receipt)[B] == (
        13,
        (
            "UL_1 AAA UW 資料庫還沒有 Strike date 2026-10-16 的價格",
            "UL_2 BBB UN 資料庫還沒有 Strike date 2026-10-16 的價格",
        ),
    )
    assert lines(receipt)[C] == (13, ()), "Strike date = Trade date：價格欄不動"
    out = read_back(tmp_path / "out.xlsx")
    assert [out[A][f"UL_1_{c}"] for c in ("進場價", "執行價", "下限價", "KO價")] == [101.25, 81, 65.8125, 101.25]
    assert [out[A][f"UL_2_{c}"] for c in ("進場價", "執行價", "下限價", "KO價")] == [52, 81, "-", 52]
    assert out[B]["UL_1_進場價"] is None and out[B]["UL_1_執行價"] == 80, "資料庫還沒有價格：維持原樣"
    assert out[C]["UL_1_進場價"] == 100


@pytest.mark.db
def test_compare_dates_written_as_dash_take_the_database_dates_and_are_listed(pg, tmp_path: Path) -> None:
    """比價日表上是 `-`、資料庫有日期：以資料庫覆寫並列出（每期觀察商品的中間期別，#418）；表上是日期、資料庫是 `-`
    或不同日期照舊保留原值。"""
    filled(pg, A)
    filled(pg, B)
    source = write_sheet(
        tmp_path / "通用.xlsx",
        [
            sheet_row(A, **{"比價日_1": "-", "比價日_2": dt.datetime(2026, 12, 1), "比價日_6": "-"}),
            sheet_row(B, **{"比價日_6": dt.datetime(2027, 5, 1)}),
        ],
    )

    receipt = backfill_generic(pg, source, tmp_path / "out.xlsx", FMT)

    a, b = (next(line for line in receipt.lines if line.tdcc == t) for t in (A, B))
    assert (a.filled, a.reasons) == (12, ("比價日_2 表上是 2026-12-01、資料庫是 -，保留原值",))
    assert a.overwritten == ("比價日_1 表上是 -，改成資料庫的 2026-11-23", "比價日_6 表上是 -，改成資料庫的 2027-04-22")
    assert (b.filled, b.reasons, b.overwritten) == (
        12,
        ("比價日_6 表上是 2027-05-01、資料庫是 2027-04-22，保留原值",),
        (),
    )
    assert (receipt.with_reasons, receipt.with_overwrites) == (2, 1)
    out = read_back(tmp_path / "out.xlsx")
    assert out[A]["比價日_1"] == dt.datetime(2026, 11, 23) and out[A]["比價日_6"] == dt.datetime(2027, 4, 22)
    assert out[A]["比價日_2"] == dt.datetime(2026, 12, 1) and out[B]["比價日_6"] == dt.datetime(2027, 5, 1)
    sheet = openpyxl.load_workbook(tmp_path / "out.xlsx").active
    assert sheet["L2"].number_format == "mm-dd-yy", "覆寫的日期沿用表上既有日期格的顯示格式"


@pytest.mark.db
def test_missing_database_data_leaves_cells_blank(pg, tmp_path: Path) -> None:
    filled(pg, A, isin=None, vwap=True, prices=False)
    pg.execute("DELETE FROM workflow.autocall_date WHERE tdcc = %s", (A,))
    filled(pg, C, vwap=True)
    source = write_sheet(
        tmp_path / "通用.xlsx",
        [
            sheet_row(A, 期初定價="VWAP", UL_1_進場價=None),
            sheet_row(C, 期初定價="VWAP", UL_2="ZZZ UN", UL_2_進場價=None),
        ],
    )

    receipt = backfill_generic(pg, source, tmp_path / "out.xlsx", FMT)

    assert lines(receipt)[A] == (
        0,
        (
            "資料庫還沒有 ISIN",
            "資料庫還沒有比價日",
            "UL_1 AAA UW 資料庫還沒有 VWAP 價格",
            "UL_2 BBB UN 資料庫還沒有 VWAP 價格",
        ),
    )
    assert lines(receipt)[C] == (13 + 4, ("UL_2 ZZZ UN 資料庫這檔沒有這個標的",))
    assert receipt.with_reasons == 2
    out = read_back(tmp_path / "out.xlsx")
    assert out[A]["UL_1_進場價"] is None and out[C]["UL_2_進場價"] is None


@pytest.mark.db
def test_a_sheet_without_the_backfill_columns_is_refused(pg, tmp_path: Path) -> None:
    headers = [h for h in HEADERS if h not in ("ISIN Code", "比價日_3")]
    source = write_sheet(tmp_path / "通用.xlsx", [sheet_row(A)], headers)

    with pytest.raises(GenericBackfillError, match="缺少回填要用的欄：ISIN Code、比價日_3，整份不處理"):
        backfill_generic(pg, source, tmp_path / "out.xlsx", FMT)
    assert not (tmp_path / "out.xlsx").exists()

    (tmp_path / "壞.xlsx").write_text("不是 Excel", encoding="utf-8")
    with pytest.raises(GenericBackfillError, match="讀不到回補檔：壞.xlsx（不是 Excel 檔或檔案已損壞），整份不處理"):
        backfill_generic(pg, tmp_path / "壞.xlsx", tmp_path / "out.xlsx", FMT)


@pytest.mark.db
def test_window_action_reads_the_reference_format(pg, pg_settings, tmp_path: Path) -> None:
    filled(pg, D)
    source = write_sheet(tmp_path / "通用.xlsx", [sheet_row(D)])

    receipt = fill_generic(pg_settings, source, tmp_path / "out.xlsx", PATHS)

    assert lines(receipt) == {D: (13, ())} and receipt.path == tmp_path / "out.xlsx"


@pytest.mark.db
def test_error_values_and_merged_cells_are_filled_and_the_source_may_be_overwritten(pg, tmp_path: Path) -> None:
    filled(pg, A)
    source = write_sheet(tmp_path / "通用.xlsx", [sheet_row(A), sheet_row(B)])
    book = openpyxl.load_workbook(source)
    sheet = book.active
    sheet["E2"] = "#VALUE!"  # 公式算錯留下的錯誤值
    sheet.merge_cells("L2:M2")  # 比價日_1、比價日_2 合併
    book.save(source)

    receipt = backfill_generic(pg, source, source, FMT)

    assert lines(receipt)[A] == (13, ())
    out = read_back(source)
    assert out[A]["ISIN Code"] == "XS0000000001", "錯誤值算空白"
    assert (out[A]["比價日_1"], out[A]["比價日_2"]) == (dt.datetime(2026, 11, 23), "-"), "合併儲存格拆開後各自回填"
    assert not openpyxl.load_workbook(source).active.merged_cells.ranges


@pytest.mark.db
def test_a_sheet_without_the_tdcc_header_is_refused(pg, tmp_path: Path) -> None:
    source = write_sheet(tmp_path / "通用.xlsx", [sheet_row(A)], [h for h in HEADERS if h != "TDCC Code"])

    with pytest.raises(GenericBackfillError, match=r"通用.xlsx 第一張工作表「工作表2」前 10 列找不到「TDCC Code」欄名"):
        backfill_generic(pg, source, tmp_path / "out.xlsx", FMT)
