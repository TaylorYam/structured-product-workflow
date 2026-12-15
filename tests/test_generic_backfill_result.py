"""回填通用讀核對結果檔（#616、ADR 0035）：不連資料庫，ELN 通用回補格式以 TDCC 從核對結果檔「回填後」回填。

- 每格的決策和資料庫來源同一份（`generic_backfill.backfill`）：ISIN、比價日；VWAP 與明日開盤價的列填四個價格，其他列不動。
- 明日開盤價看貼上存下來的起單建檔（#683）算出的 Strike date（`backup_source.later_strikes`）；起單建檔沒有這檔時價格欄不動並寫原因。
- 核對結果檔沒有這檔、標的代號對不到時維持空白並寫原因。
- 同一組資料，資料庫來源與核對結果檔來源填出的檔案逐格相同（`db` 測試）。
表、商品、價格與日期全部虛構（tests/backup_synth.py、tests/order_synth.py）。
"""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

import openpyxl
import pytest

from backup_synth import write_pasted
from order_synth import A as ORDER_A
from order_synth import B as ORDER_B
from order_synth import sheet_line
from sp_workflow.backup_batch import ORDER_FILE, read_orders_file
from sp_workflow.backup_source import fill_generic, later_strikes
from sp_workflow.generic_backfill import (
    NOT_FOUND,
    RESULT_NOT_FOUND,
    RESULT_REPEATED,
    UNKNOWN_STRIKE,
    DatabaseValues,
    GenericBackfillError,
    ResultFileValues,
    backfill,
)
from sp_workflow.import_config import load_import_config
from sp_workflow.product_store import read_many
from sp_workflow.reference_values import sheet_values
from test_generic_backfill import DAY_1, DAY_6, FMT, PATHS, TRADE, A, B, C, D, filled, lines, read_back, sheet_row
from test_generic_backfill import write_sheet as write_generic

E = "147199990005"
ISIN = "XS0000000001"
PRICES = ("進場價", "執行價", "下限價", "KO價")


def result_row(tdcc: str, **cells) -> dict:
    """核對結果檔「回填後」的一列：ISIN、比價日（1、6 有值，其他是不需要填的期別）、兩檔標的的價格。"""
    row = {
        "TS/IIS完成檢核": "V",
        "交易日期": TRADE,
        "Product": "FCN",
        "TDCC Code": tdcc,
        "ISIN Code": ISIN,
        "交易日": TRADE,
        "期初定價": "收盤價",
        **{f"比價日_{n}": {1: DAY_1, 6: DAY_6}.get(n, "-") for n in range(1, 13)},
        "UL_1": "AAA UW",
        "UL_1_進場價": 101.25,
        "UL_1_執行價": 81,
        "UL_1_下限價": 65.8125,
        "UL_1_KO價": 101.25,
        "UL_2": "BBB UN",
        "UL_2_進場價": 52,
        "UL_2_執行價": 81,
        "UL_2_下限價": "-",
        "UL_2_KO價": 52,
        **{f"UL_{i}{s}": "-" for i in range(3, 6) for s in ("", "_進場價", "_執行價", "_下限價", "_KO價")},
    }
    row.update(cells)
    return row


def write_result(path: Path, rows: list[dict], *, title: str = "回填後") -> Path:
    """核對結果檔：第一張工作表「回填後」照匯入格式（第 1 列標題、第 2 列表頭），再一張錯誤清單。"""
    imp = FMT.import_format
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = title
    sheet.cell(1, 1, imp.title)
    for k, header in enumerate(imp.columns, start=1):
        sheet.cell(imp.header_row, k, header)
    for r, row in enumerate(rows, start=imp.header_row + 1):
        for k, header in enumerate(imp.columns, start=1):
            sheet.cell(r, k, row.get(header))
    book.create_sheet("錯誤清單").append(["TDCC Code", "PDF 檔名", "PDF 頁碼", "錯訊", "應改為"])
    book.save(path)
    return path


def prices_of(row: dict, i: int) -> list:
    return [row[f"UL_{i}_{c}"] for c in PRICES]


def test_isin_dates_and_vwap_prices_come_from_the_result_file(tmp_path: Path) -> None:
    """ISIN、比價日從「回填後」填；VWAP 的列填四個價格（含覆寫），收盤價的列不動價格欄；結果檔沒有這檔維持空白。"""
    result = write_result(tmp_path / "結果.xlsx", [result_row(A), result_row(B, 期初定價="VWAP")])
    source = write_generic(
        tmp_path / "通用.xlsx",
        [sheet_row(A), sheet_row(B, 期初定價="VWAP", UL_1="aaa uw", UL_2_進場價=None), sheet_row(C)],
    )

    receipt = backfill(ResultFileValues(result, FMT, {}), source, tmp_path / "out.xlsx", FMT)

    assert lines(receipt) == {A: (13, ()), B: (13 + 8, ()), C: (0, (RESULT_NOT_FOUND,))}
    assert (receipt.cells, receipt.not_found, receipt.with_reasons) == (34, 1, 0)
    out = read_back(tmp_path / "out.xlsx")
    assert out[A]["ISIN Code"] == ISIN
    assert out[A]["比價日_1"] == dt.datetime(2026, 11, 23) and out[A]["比價日_6"] == dt.datetime(2027, 4, 22)
    assert {out[A][f"比價日_{n}"] for n in (2, 3, 4, 5, *range(7, 13))} == {"-"}
    assert prices_of(out[A], 1) == [100, 80, 65, 100], "收盤價的列不動價格欄"
    assert prices_of(out[B], 1) == [101.25, 81, 65.8125, 101.25], "VWAP：依代號配對、覆寫"
    assert prices_of(out[B], 2) == [52, 81, "-", 52], "結果檔是 - 的價格寫 -"
    assert out[C]["ISIN Code"] is None and out[C]["比價日_1"] is None


def test_next_open_rows_follow_the_strike_dates_from_the_backup(tmp_path: Path) -> None:
    """明日開盤價（Strike date 不是 Trade date）的列填四個價格；同一天開盤價的列不動；起單建檔沒有的開盤價列寫原因。"""
    later = dt.date(2026, 10, 16)
    result = write_result(
        tmp_path / "結果.xlsx",
        [result_row(t, 期初定價="開盤價") for t in (A, B, C)] + [result_row(D)],
    )
    source = write_generic(
        tmp_path / "通用.xlsx", [sheet_row(t, 期初定價="開盤價") for t in (A, B, C)] + [sheet_row(D)]
    )

    receipt = backfill(ResultFileValues(result, FMT, {A: later, B: None}), source, tmp_path / "out.xlsx", FMT)

    assert lines(receipt) == {A: (13 + 8, ()), B: (13, ()), C: (13, (UNKNOWN_STRIKE,)), D: (13, ())}
    out = read_back(tmp_path / "out.xlsx")
    assert prices_of(out[A], 1) == [101.25, 81, 65.8125, 101.25]
    assert prices_of(out[B], 1) == prices_of(out[C], 1) == prices_of(out[D], 1) == [100, 80, 65, 100]


def test_missing_values_and_unmatched_codes_stay_blank_with_reasons(tmp_path: Path) -> None:
    result = write_result(
        tmp_path / "結果.xlsx",
        [
            result_row(A, **{"ISIN Code": None, "比價日_3": None, "UL_1_進場價": None}, 期初定價="VWAP"),
            result_row(B, 期初定價="VWAP"),
        ],
    )
    source = write_generic(
        tmp_path / "通用.xlsx",
        [sheet_row(A, 期初定價="VWAP", UL_1_進場價=None), sheet_row(B, 期初定價="VWAP", UL_2="ZZZ UN")],
    )

    receipt = backfill(ResultFileValues(result, FMT, {}), source, tmp_path / "out.xlsx", FMT)

    assert lines(receipt) == {
        A: (4, ("核對結果檔還沒有 ISIN", "核對結果檔還沒有比價日", "UL_1 AAA UW 核對結果檔還沒有 VWAP 價格")),
        B: (13 + 4, ("UL_2 ZZZ UN 核對結果檔這檔沒有這個標的",)),
    }
    out = read_back(tmp_path / "out.xlsx")
    assert out[A]["ISIN Code"] is None and out[A]["比價日_1"] is None and out[A]["UL_1_進場價"] is None
    assert prices_of(out[B], 2) == [50.5, 40.4, 32.825, 50.5], "代號對不到：維持原樣"


def test_repeated_rows_are_used_only_when_they_agree(tmp_path: Path) -> None:
    result = write_result(
        tmp_path / "結果.xlsx",
        [result_row(A), result_row(A), result_row(B), result_row(B, **{"ISIN Code": "XS0000000002"})],
    )
    source = write_generic(tmp_path / "通用.xlsx", [sheet_row(A), sheet_row(B)])

    receipt = backfill(ResultFileValues(result, FMT, {}), source, tmp_path / "out.xlsx", FMT)

    assert lines(receipt) == {A: (13, ()), B: (0, (RESULT_REPEATED,))}
    assert receipt.not_found == 1


def test_a_file_that_is_not_a_result_file_is_refused(tmp_path: Path) -> None:
    source = write_generic(tmp_path / "通用.xlsx", [sheet_row(A)])
    other = write_result(tmp_path / "別的.xlsx", [result_row(A)], title="工作表1")

    with pytest.raises(GenericBackfillError, match="第一張工作表是「工作表1」不是「回填後」"):
        backfill(ResultFileValues(other, FMT, {}), source, tmp_path / "out.xlsx", FMT)
    with pytest.raises(GenericBackfillError, match="找不到核對結果檔 沒有.xlsx"):
        backfill(ResultFileValues(tmp_path / "沒有.xlsx", FMT, {}), source, tmp_path / "out.xlsx", FMT)
    assert not (tmp_path / "out.xlsx").exists()


def test_a_result_file_missing_a_column_says_the_problem_once(tmp_path: Path) -> None:
    """核對結果檔缺必要欄：讀參考條件表那邊的問題接「整份不處理」，不重複「整批不核對」（逐字，#731）。"""
    source = write_generic(tmp_path / "通用.xlsx", [sheet_row(A)])
    result = write_result(tmp_path / "缺欄.xlsx", [result_row(A)])
    book = openpyxl.load_workbook(result)
    book["回填後"].cell(FMT.import_format.header_row, FMT.import_format.columns.index("KO(%)") + 1, "不是欄名")
    book.save(result)

    with pytest.raises(GenericBackfillError) as caught:
        backfill(ResultFileValues(result, FMT, {}), source, tmp_path / "out.xlsx", FMT)
    problem = "核對結果檔 缺欄.xlsx 讀不了：參考條件表「回填後」缺少必要欄：KO(%)"
    assert caught.value.brief == problem, "只有問題：備援的寄信草稿接自己的後果（#731）"
    assert str(caught.value) == f"{problem}，整份不處理"
    assert not (tmp_path / "out.xlsx").exists()


def test_later_strikes_follow_the_order_sheet_rules(tmp_path: Path) -> None:
    """明日開盤價的 Strike date 是交易日之後日股的下一個營業日；收盤價是 None；算不出 Strike date 的不在結果裡。"""
    third = "029199990003"
    lines_ = [
        sheet_line(ORDER_A),
        sheet_line(ORDER_B, {"Currency": "JPY", "BBG Code 1": "1111 JT", "BBG Code 2": None, "期初價格": "明日開盤價"}),
        sheet_line(third, {"Trade date": None, "期初價格": "明日開盤價"}),
    ]
    _, orders = write_pasted(tmp_path, order_lines=lines_)
    cells, _ = read_orders_file(orders)

    assert later_strikes(cells, orders, load_import_config(PATHS)) == {ORDER_A: None, ORDER_B: dt.date(2026, 10, 16)}


def test_fill_generic_reads_the_result_file_and_the_backup_without_a_database(tmp_path: Path) -> None:
    """備援視窗的回填通用：核對結果檔 + 貼上存下來的起單建檔（看明日開盤價），不連資料庫。"""
    _, orders = write_pasted(tmp_path)  # 起單建檔：A 收盤價、B 明日開盤價（1111 JT）
    jp = {"UL_1": "1111 JT", "UL_1_進場價": 1234.5, "UL_1_執行價": 987.6, "UL_1_下限價": 802.425, "UL_1_KO價": 1234.5}
    jp |= {f"UL_2{s}": "-" for s in ("", "_進場價", "_執行價", "_下限價", "_KO價")}
    result = write_result(
        tmp_path / "結果.xlsx",
        [result_row(ORDER_A, 期初定價="開盤價"), result_row(ORDER_B, 期初定價="開盤價", **jp)],
    )
    generic = jp | {"UL_1_進場價": None, "UL_1_執行價": None, "UL_1_下限價": None, "UL_1_KO價": None}
    source = write_generic(
        tmp_path / "通用.xlsx",
        [sheet_row(ORDER_A, 期初定價="開盤價"), sheet_row(ORDER_B, 期初定價="開盤價", **generic)],
    )

    receipt = fill_generic(source, result, orders, tmp_path / "out.xlsx", PATHS)

    assert lines(receipt) == {ORDER_A: (13, ()), ORDER_B: (13 + 4, ())}
    out = read_back(tmp_path / "out.xlsx")
    assert prices_of(out[ORDER_B], 1) == [1234.5, 987.6, 802.425, 1234.5], "明日開盤價：填四個價格"
    assert prices_of(out[ORDER_A], 1) == [100, 80, 65, 100], "同一天開盤價：不動"

    (tmp_path / "壞.txt").write_bytes("不是 UTF-8".encode("big5"))
    (tmp_path / "交易明細.txt").write_text(orders.read_text(encoding="utf-8").replace("TDCC", "XX"), encoding="utf-8")
    cases = (
        (tmp_path / "壞.txt", "壞.txt 不是備援視窗存的文字檔"),
        (tmp_path / "交易明細.txt", "交易明細.txt：貼上的起單建檔前 5 列找不到表頭（TDCC）"),
        (tmp_path / ORDER_FILE.replace(".txt", "_沒有.txt"), "讀不到起單建檔檔"),
    )
    for broken, what in cases:
        with pytest.raises(GenericBackfillError, match=re.escape(what)) as caught:
            fill_generic(source, result, broken, tmp_path / "out2.xlsx", PATHS)
        message = str(caught.value)
        assert str(tmp_path) not in message, "只寫檔名，不印完整路徑"
        assert message.endswith("，整份不處理") and "整份不讀" not in message, "結尾只有一個「整份不處理」"
    assert not (tmp_path / "out2.xlsx").exists()


@pytest.mark.db
def test_database_and_result_file_fill_the_same_cells(pg, tmp_path: Path) -> None:
    """同一組資料放進資料庫與核對結果檔「回填後」（`reference_values.sheet_values` 排出的那一列），兩邊填出的檔案逐格相同：
    收盤價、VWAP、明日開盤價、資料庫沒有的那一檔。"""
    for tdcc in (A, B, C):
        filled(pg, tdcc, vwap=tdcc == B)
    pg.execute("UPDATE workflow.product SET strike_date = trade_date + 1 WHERE tdcc = %s", (C,))
    stored = read_many(pg, [A, B, C])
    imp, columns = FMT.import_format, FMT.columns
    rows = []
    for found in stored.values():
        values = sheet_values(found, FMT.empty_value)
        rows.append({h: values.get(columns[h]) for h in imp.columns if h in columns})
    result = write_result(tmp_path / "結果.xlsx", rows)
    strikes = {t: (s.columns["strike_date"] if t == C else None) for t, s in stored.items()}
    source = write_generic(
        tmp_path / "通用.xlsx",
        [
            sheet_row(A, **{"比價日_6": "-"}),
            sheet_row(B, 期初定價="VWAP", UL_2_進場價=None),
            sheet_row(C, 期初定價="開盤價", UL_1_進場價=None),
            sheet_row(D),
        ],
    )

    from_db = backfill(DatabaseValues(pg), source, tmp_path / "資料庫.xlsx", FMT)
    from_result = backfill(ResultFileValues(result, FMT, strikes), source, tmp_path / "結果檔.xlsx", FMT)

    assert [(line.tdcc, line.filled, len(line.reasons), len(line.overwritten)) for line in from_db.lines] == [
        (line.tdcc, line.filled, len(line.reasons), len(line.overwritten)) for line in from_result.lines
    ]
    assert lines(from_db)[D] == (0, (NOT_FOUND,)) and lines(from_result)[D] == (0, (RESULT_NOT_FOUND,))
    assert lines(from_db)[C][0] == 13 + 8, "明日開盤價兩邊都填四個價格"
    db_sheet = openpyxl.load_workbook(tmp_path / "資料庫.xlsx").active
    result_sheet = openpyxl.load_workbook(tmp_path / "結果檔.xlsx").active
    assert [[(c.value, c.number_format) for c in row] for row in db_sheet.iter_rows()] == [
        [(c.value, c.number_format) for c in row] for row in result_sheet.iter_rows()
    ]
